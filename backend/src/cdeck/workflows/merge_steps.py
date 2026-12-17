"""A Merge step (ADR-0042): merging the Task's branch through its Pull request, by the Project's
method, once the Project lets Runs merge without you. It holds back rather than guesses: anything
it can't tell, or doesn't like, Fails the step and leaves the branch as it is.

`Runs` carries the step out with no transaction open, since GitHub and git's network are asked
here, and writes what comes of it. This module decides: `facts_of` reads the board, `carry_out`
asks GitHub and git and says what the step comes to, `Skipped`, `Failed`, `Merged` or `Stopped`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board import merging
from cdeck.board.errors import DomainError, InvalidInput, RuleViolation, UpstreamFailure
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.git import Git
from cdeck.github import GitHub
from cdeck.workflows.combining import entries
from cdeck.workflows.models import Run, Step

# Why a Skipped step was Skipped, by the code, in words for the Run page.
SKIP_TEXT = {
    "child_run": (
        "This is a Child Run: its work reaches the default branch through its Parent Run, so "
        "it merges nothing itself."
    ),
    "no_repo": "The Project has no GitHub repo, so there is nothing to merge into.",
    "switch_off": (
        "The Project does not let Runs merge without you (Let Runs merge without you is off), "
        "so nothing was merged. The Task waits To review: Merge it yourself."
    ),
    "left_out": (
        "A Combine step before this one left out a Child Task that is not in Done, or one that "
        "was Cancelled, so nothing was merged. Look at what was left out, then Merge it yourself."
    ),
}

# What the detail of a finding is called, where a Merge step puts it in its failure's words.
_DETAIL_LABEL = {
    "conflict": "Conflicts in",
    "conflict_unchecked": "Git said",
    "github_changes": "Changed",
    "github_changes_unchecked": "Git said",
    "checks_failed": "Failed",
}

# The finding that Fails the step, by its code, in the order they are looked at.
_FAILING_FINDINGS = (
    ("unavailable", "merge_unavailable"),
    ("wrong_base", "merge_wrong_base"),
    ("conflict", "merge_conflict"),
    ("conflict_unchecked", "merge_unchecked"),
    ("github_changes", "merge_github_changes"),
    ("github_changes_unchecked", "merge_unchecked"),
    ("uncommitted_work", "merge_worktree_dirty"),
)


@dataclass(frozen=True)
class Facts:
    """What the board says of a Merge step as it begins."""

    task_id: int
    is_child_run: bool
    repo: str | None
    switch_on: bool
    method: str
    left_out: bool  # an earlier Combine step of the Run left a Child Task out
    accepted_head: str | None  # where the Task's branch was after the Run's last file change


@dataclass(frozen=True)
class Skipped:
    reason: str  # a code of SKIP_TEXT


@dataclass(frozen=True)
class Failed:
    code: str
    message: str | None


@dataclass(frozen=True)
class Merged:
    merged: merging.Merged
    output: dict[str, Any]  # the Pull request's URL, the head, the merge commit and the method


@dataclass(frozen=True)
class Stopped:
    """The Run ended meanwhile, by a Cancel: nothing was merged."""


Outcome = Skipped | Failed | Merged | Stopped

# Asked again just before something is written to GitHub: None if the step may go on, else the
# outcome it comes to now (the Run was ended, or the Project's switch was turned off).
Recheck = Callable[[], Skipped | Stopped | None]


def facts_of(db: Session, run: Run, step: Step) -> Facts:
    """Read the board for a Merge step. The caller ends the transaction before anything slow."""
    assert run.id is not None
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    earlier = list(
        db.exec(
            select(Step)
            .where(Step.run_id == run.id, col(Step.position) < step.position)
            .order_by(col(Step.position))
        )
    )
    return Facts(
        task_id=task.id,
        is_child_run=run.parent_run_id is not None,
        repo=project.github_repo,
        switch_on=project.merge_without_you,
        method=project.merge_method,
        left_out=any(_left_out(s) for s in earlier),
        accepted_head=accepted_head(earlier, step),
    )


def _left_out(step: Step) -> bool:
    return step.type == "combine" and bool(entries((step.output or {}).get("left_out")))


def accepted_head(earlier: list[Step], step: Step) -> str | None:
    """Where the Task's branch was meant to be at the end of the Run's work: the head a Retry took
    as accepted, else the one the newest Step that changed files left (a Combine step's tip).
    """
    if step.end_commit is not None:
        return step.end_commit
    for found in reversed(earlier):
        if found.type == "combine" and found.state == "succeeded":
            tip = (found.output or {}).get("tip")
            if isinstance(tip, str):
                return tip
        elif found.end_commit is not None:
            return found.end_commit
    return None


def skip_of(facts: Facts) -> Skipped | None:
    """Why the step is Skipped from what the board says, if it is."""
    if facts.is_child_run:
        return Skipped("child_run")
    if facts.repo is None:
        return Skipped("no_repo")
    if not facts.switch_on:
        return Skipped("switch_off")
    if facts.left_out:
        return Skipped("left_out")
    return None


def carry_out(
    db: Session, git: Git, github: GitHub, facts: Facts, run_id: int, recheck: Recheck
) -> Outcome:
    """What a Merge step comes to. Whether the step is Skipped is the caller's to have asked
    (`skip_of`). No transaction is open when this is called or when it returns.

    An answer that the head was merged already comes first: a Retry after the user merged by hand,
    or after a merge whose answer was lost, merges nothing again.
    """
    try:
        found = merging.assess(db, git, github, facts.task_id, own_run=run_id)
    except UpstreamFailure as error:
        return Failed("merge_github_unavailable", error.message)
    except DomainError as error:
        return Failed("merge_unavailable", error.message)
    if not found.available:
        return Skipped("no_repo")
    if found.merged is None and (failure := _failure_of(found, facts)) is not None:
        return failure
    if (stop := recheck()) is not None:
        return stop
    try:
        prepared = merging.prepare(
            git, github, facts.task_id, found, facts.method, found.title, found.body
        )
    except RuleViolation as error:
        code = "merge_push_failed" if error.reason == "push_failed" else "merge_refused"
        return Failed(code, error.message)
    except UpstreamFailure as error:
        return Failed("merge_github_unavailable", error.message)
    except InvalidInput as error:
        return Failed("merge_refused", error.message)
    if prepared.merged is None:
        # The checks of the very commit that is pushed, which are read after the push.
        assert found.repo is not None and found.head is not None
        checks = merging.read_commit_checks(github, found.repo, found.head)
        if (failure := _checks_failure(checks)) is not None:
            return failure
        if (stop := recheck()) is not None:
            return stop
    try:
        merged = merging.complete(github, facts.task_id, found, prepared)
    except DomainError as error:
        return Failed("merge_refused", error.message)
    return Merged(merged, output_of(merged))


def output_of(merged: merging.Merged) -> dict[str, Any]:
    return {
        "pull_request": merged.url,
        "head": merged.head,
        "merge_commit": merged.merge_commit,
        "method": merged.method,
    }


def _failure_of(found: merging.Assessment, facts: Facts) -> Failed | None:
    """The first thing found that Fails the step, if any; the branch's head is looked at after
    what git and GitHub said of the branch, as a Retry may be what moves it.
    """
    for code, failure in _FAILING_FINDINGS:
        for finding in found.findings:
            if finding.code == code:
                return Failed(failure, _words(finding))
    if facts.accepted_head is None:
        return Failed("merge_branch_unknown", None)
    if found.head != facts.accepted_head:
        return Failed(
            "merge_branch_moved",
            f"It was at {facts.accepted_head[:12]} and is at {(found.head or '')[:12]}.",
        )
    return None


def _checks_failure(checks: Any) -> Failed | None:
    """Until a Merge step waits for checks, one that is running or has failed Fails it."""
    if checks is None:
        return Failed("merge_checks_unread", None)
    if checks.state == "failed":
        return Failed("merge_check_failed", f"Failed: {', '.join(checks.failed)}.")
    if checks.state == "running":
        return Failed("merge_checks_running", None)
    return None


def _words(finding: merging.Finding) -> str:
    if finding.detail and finding.code in _DETAIL_LABEL:
        return f"{_DETAIL_LABEL[finding.code]}: {finding.detail}."
    return finding.message
