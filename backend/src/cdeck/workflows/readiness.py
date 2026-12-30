"""What the Run page and the Merge dialog show of whether a Run is ready to merge (ADR-0073,
ADR-0075), and the Note cdeck writes when you merge a Run that is not.

The verdict is `merge_verdict.read`'s, and holds for one commit: a commit made on the Task's branch
since ends it. A Run that is not judged, or whose verdict has ended, is shown as far as known.
"""

import logging
from contextlib import suppress

from pydantic import BaseModel
from sqlmodel import Session, col, select

from cdeck.board import notes
from cdeck.board.models import Note
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError
from cdeck.workflows import files, findings, merge_verdict
from cdeck.workflows.merge_verdict import (
    CommitSince,
    FindingCounts,
    MergeVerdict,
    ReviewCheck,
    TestCheck,
    VerifyState,
)
from cdeck.workflows.models import MERGE_STEP_TYPE, UNFINISHED_RUN_STATES, Run

logger = logging.getLogger(__name__)


class NamedFinding(BaseModel):
    """A finding that is still open, or that you overruled."""

    step: str
    number: int
    title: str
    overruled: bool


class ReadinessRead(BaseModel):
    """Whether a Run is ready to merge, as far as known."""

    run_id: int
    ready: bool | None  # None: the Run is not judged, or a commit was made since the verdict
    code: str | None = None  # why not, where `ready` is False
    reason: str | None = None
    moved: bool = False  # a commit was made since the verdict, which no longer holds
    commits_since_verdict: int | None = None  # where `moved`; None where git can't count them
    # False where the Workflow's Merge step lacks the key: there is a line that says so.
    names_review: bool = True
    names_test: bool = True
    reviews: list[ReviewCheck] | None = None
    test: TestCheck | None = None
    verify: VerifyState = "none"
    commits_since_review: list[CommitSince] | None = None
    default_moved_on: bool | None = None
    findings: FindingCounts = FindingCounts()
    named: list[NamedFinding] = []


def latest_run(db: Session, task_id: int) -> Run | None:
    query = select(Run).where(Run.task_id == task_id).order_by(col(Run.id).desc())
    return db.exec(query).first()


def of_task(db: Session, git: Git, task_id: int) -> ReadinessRead | None:
    """That of the Task's latest Run; None where there is nothing to show."""
    run = latest_run(db, task_id)
    return None if run is None else of_run(db, git, run)


def of_run(db: Session, git: Git, run: Run) -> ReadinessRead | None:
    """What is shown of the Run; None where it has no verdict and nothing is known yet."""
    verdict = merge_verdict.read(run)
    if verdict is None and run.state in UNFINISHED_RUN_STATES:
        return None
    assert run.id is not None
    merge = None
    if run.parent_run_id is None:
        merge = next(
            (s for s in files.walk(run.workflow.get("steps", [])) if s["type"] == MERGE_STEP_TYPE),
            None,
        )
    task = get_task(db, run.task_id)
    directory = get_project(db, task.project_id).working_dir
    head = None
    if task.worktree_branch is not None:
        with suppress(GitError):
            head = git.refs(directory).get(f"refs/heads/{task.worktree_branch}")
    named = _named(db, run)
    if verdict is None:
        return _known(db, git, run, merge, directory, head, named)
    return _judged(git, run.id, verdict, merge, directory, head, named)


def _judged(
    git: Git,
    run_id: int,
    verdict: MergeVerdict,
    merge: dict | None,
    directory: str,
    head: str | None,
    named: list[NamedFinding],
) -> ReadinessRead:
    moved = verdict.commit is not None and head is not None and head != verdict.commit
    since = verdict.commits_since_review
    count = None
    if moved:
        later = merge_verdict.commits_since(git, directory, verdict.commit, head)
        count = None if later is None else len(later)
        since = None if since is None or later is None else since + later
    return ReadinessRead(
        run_id=run_id,
        ready=None if moved else verdict.ready,
        code=None if moved else verdict.code,
        reason=None if moved else verdict.reason,
        moved=moved,
        commits_since_verdict=count,
        names_review=merge is None or verdict.reviews is not None,
        names_test=merge is None or verdict.test is not None,
        reviews=verdict.reviews,
        test=verdict.test,
        verify=verdict.verify,
        commits_since_review=since,
        default_moved_on=verdict.default_moved_on,
        findings=verdict.findings,
        named=named,
    )


def _known(
    db: Session,
    git: Git,
    run: Run,
    merge: dict | None,
    directory: str,
    head: str | None,
    named: list[NamedFinding],
) -> ReadinessRead | None:
    """A Run that is not judged: what its records say, leaving out what never came to run."""
    assert run.id is not None
    claims = merge_verdict.claims_of(db, run, merge or {}, None)
    reviews = None
    if claims.reviews is not None:
        reviews = [r for r in claims.reviews if r.why != "never_ran"]
    found = ReadinessRead(
        run_id=run.id,
        ready=None,
        names_review=merge is None or "reviewed" in merge,
        names_test=merge is None or "tested" in merge,
        reviews=reviews or None,
        test=claims.test if claims.test_ran else None,
        verify=claims.verify,
        commits_since_review=merge_verdict.commits_since(
            git, directory, claims.review_commit, head
        ),
        findings=claims.findings,
        named=named,
    )
    nothing = (
        found.names_review
        and found.names_test
        and found.reviews is None
        and found.test is None
        and found.verify == "none"
        and found.findings == FindingCounts()
    )
    return None if nothing else found


def _named(db: Session, run: Run) -> list[NamedFinding]:
    """The findings still open, then those you overruled that are not."""
    still_open: list[NamedFinding] = []
    overruled: list[NamedFinding] = []
    for one in findings.of_run(db, run):
        for finding in one.findings:
            number = int(finding["number"])
            named = NamedFinding(
                step=one.key,
                number=number,
                title=str(finding.get("title", "")),
                overruled=number in one.overruled,
            )
            if finding["state"] == "open":
                still_open.append(named)
            elif named.overruled:
                overruled.append(named)
    return still_open + overruled


def note_merged_anyway(db: Session, task_id: int, head: str) -> None:
    """Note on the Task what you merged past, if the Run was not ready to merge `head`, the commit
    that went in. Called once, after a press of Merge that merged.
    """
    run = latest_run(db, task_id)
    verdict = None if run is None else merge_verdict.read(run)
    if run is None or verdict is None or verdict.ready or verdict.commit not in (None, head):
        return
    lines = [f"Merged anyway at {head[:12]}, though the Run was not ready to merge."]
    lines.append(f"Why not: {verdict.reason}")
    lines += _also_merged_past(verdict)
    still_open = [
        f"- {one.key} #{finding['number']}: {finding.get('title', '')}"
        for one in findings.of_run(db, run)
        for finding in one.findings
        if finding["state"] == "open"
    ]
    if still_open:
        listed = "\n".join(still_open)
        lines.append(f"Findings open when merged:\n{listed}")
    db.commit()
    lock_out_other_changes(db)
    text = "\n\n".join(lines)[: notes.NOTE_MAX_LENGTH]
    db.add(Note(task_id=task_id, author=notes.CDECK, text=text))
    db.commit()


def _also_merged_past(verdict: MergeVerdict) -> list[str]:
    """The checks that did not hold and that the reason, which names the first, leaves out."""
    lines = []
    test = verdict.test
    if test is not None and not test.holds and verdict.code != "merge_not_tested":
        lines.append(f"`{test.step}.{test.field}` did not show the commit as tested either.")
    if verdict.verify == "failed" and verdict.code != "verify_failed":
        lines.append("A Verify command did not pass either.")
    return lines
