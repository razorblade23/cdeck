"""A press of Merge that waits for checks (ADR-0086): between `merging.prepare` and
`merging.complete`. The checks are judged as a Merge step judges them (`merge_step.judge`), and once
they allow the merge the branch is assessed afresh. Nothing is merged once you gave up: by
**Stop waiting**, by moving the Task to Done or deleting it, or by stopping cdeck.

No transaction, write lock or Sync turn is held between looks.
"""

import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Protocol

from sqlmodel import Session, select

from cdeck.board import merge_progress, merging
from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.models import Task, utcnow
from cdeck.git import Git
from cdeck.github import GitHub
from cdeck.workflows import merge_step


class Pacing(Protocol):
    """The time a waiting merge goes by, which only a test replaces."""

    def now(self) -> datetime: ...

    def pause(self, wake: threading.Event, stopping: threading.Event) -> None:
        """Wait until the next look: less once `wake` is set or cdeck is to stop."""


class RealPacing:
    def now(self) -> datetime:
        return utcnow()

    def pause(self, wake: threading.Event, stopping: threading.Event) -> None:
        # Two events can't be waited for at once, so `stopping` is looked at often.
        for _ in range(int(merge_step.LOOK_EVERY.total_seconds() * 5)):
            if stopping.is_set() or wake.wait(0.2):
                return


def wait_for_checks(
    db: Session,
    git: Git,
    github: GitHub,
    task_id: int,
    assessment: merging.Assessment,
    prepared: merging.Prepared,
    *,
    pacing: Pacing,
    stopping: threading.Event,
    changed: Callable[[], object],
) -> tuple[merging.Assessment, merging.Prepared]:
    """Wait until the checks of the pushed commit allow the merge, and return what `complete` is to
    be given: the branch as assessed just before merging. Raises where nothing is to be merged.
    """
    repo, branch = assessment.repo, assessment.branch
    assert repo is not None and branch is not None
    merges = merge_progress.of(db.get_bind())
    wait = merge_step.Wait(prepared.url, prepared.head, prepared.method, pacing.now(), seen=False)
    claim = merges.start_waiting(task_id)
    changed()
    while True:
        claim.wake.clear()
        _still_wanted(db, merges, task_id, stopping, done_too=False)
        pull = merging.read_back(github, repo, branch, prepared.url)
        if pull is not None and pull.head_commit == prepared.head:  # merged on GitHub meanwhile
            done = merging.Merged(pull.url, prepared.head, prepared.method, pull.merge_commit, pull)
            _only_finishing(merges, task_id)
            changed()
            return assessment, replace(prepared, merged=done)
        _still_wanted(db, merges, task_id, stopping)
        verdict = merge_step.judge(github, repo, wait, pacing.now())
        if isinstance(verdict, merge_step.Failed):
            raise _failure(task_id, verdict)
        if isinstance(verdict, merge_step.Waiting):
            wait = verdict.wait
        elif isinstance(verdict, merge_step.Go):
            try:
                found = merging.assess(db, git, github, task_id, read_checks=False)
            except UpstreamFailure:
                if pacing.now() - wait.started_at >= merge_step.GIVE_UP_AFTER:
                    raise
            else:
                _still_wanted(db, merges, task_id, stopping)
                if found.merged is not None:
                    _only_finishing(merges, task_id)
                    return found, merging.prepare(git, github, task_id, found, prepared.method)
                _ensure_unchanged(task_id, assessment, found, prepared)
                if not merges.start_merging(task_id):  # a stop came in just now
                    raise _stopped(task_id)
                changed()
                return found, prepared
        pacing.pause(claim.wake, stopping)


def _only_finishing(merges: merge_progress.Merges, task_id: int) -> None:
    """GitHub merged the commit, so there is nothing left to stop: only the Task to finish."""
    merges.update(task_id, waiting_since=None, mode="finish")


def _still_wanted(
    db: Session,
    merges: merge_progress.Merges,
    task_id: int,
    stopping: threading.Event,
    done_too: bool = True,
) -> None:
    """Raise if the merge was given up. Only a move to Done since the press gives it up, not that
    the Task was in Done already. With `done_too=False` such a move doesn't either, as a Sync makes
    it once the Pull request is merged on GitHub.
    """
    if stopping.is_set():
        raise RuleViolation(
            "merge_stopped",
            "cdeck was stopped while waiting for checks, so nothing was merged.",
            task_id=task_id,
        )
    claim = merges.claimed(task_id)
    task = db.exec(select(Task).where(Task.id == task_id)).first()
    gone = task is None or task.created_at != claim.created_at
    finished = False
    if task is not None and not gone:
        if claim.in_done and task.column != "done":  # taken out of Done: a move back counts
            merges.update(task_id, in_done=False, left_done_at=task.left_done_at)
        else:
            finished = (
                task.column == "done" and not claim.in_done
            ) or task.left_done_at != claim.left_done_at
    db.commit()
    if claim.stop_asked:
        raise _stopped(task_id)
    if gone:
        raise RuleViolation(
            "merge_stopped",
            "The Task was deleted while waiting for checks, so nothing was merged.",
            task_id=task_id,
        )
    if done_too and finished:
        raise RuleViolation(
            "merge_stopped",
            "The Task was moved to Done while waiting for checks, so nothing was merged.",
            task_id=task_id,
        )


def _stopped(task_id: int) -> RuleViolation:
    return RuleViolation(
        "merge_stopped",
        "You stopped waiting, so nothing was merged. The Pull request is still open.",
        task_id=task_id,
    )


# What a wait that `merge_step.judge` ended says, by its code.
_WORDS = {
    "merge_check_failed": "A check failed, so nothing was merged.",
    "merge_checks_unread": (
        "GitHub could not be asked about the checks for 60 minutes, so nothing was merged."
    ),
    "merge_checks_timeout": "The checks were not done after 60 minutes, so nothing was merged.",
}


def _failure(task_id: int, failed: merge_step.Failed) -> RuleViolation:
    words = _WORDS[failed.code]
    if failed.message:
        words = f"{words}\n{failed.message}"
    return RuleViolation(failed.code, words, task_id=task_id)


def _ensure_unchanged(
    task_id: int,
    before: merging.Assessment,
    found: merging.Assessment,
    prepared: merging.Prepared,
) -> None:
    """Refuse to merge what changed since the commit was pushed and its checks were awaited."""
    if found.repo != before.repo:
        raise RuleViolation(
            "unavailable",
            "The Project's GitHub repo changed while waiting for checks, so nothing was merged.",
            task_id=task_id,
        )
    if (refusal := merging.press_refusal(found)) is not None:
        raise RuleViolation(refusal.code, refusal.message, task_id=task_id)
    pull = found.pull_request
    if found.head != prepared.head:
        raise merging.branch_moved(task_id)
    if pull is None:
        raise RuleViolation(
            "merge_refused",
            "The Pull request is no longer open, so nothing was merged.",
            task_id=task_id,
        )
    if pull.head_commit != prepared.head:
        raise merging.branch_moved(task_id)
