"""Whether a Run is ready to merge (ADR-0073): what its Merge step's `reviewed` and `tested` claim,
cdeck's own checks of the Task's branch, and what is stored of both as `Run.merge_verdict`.

`claims_of` reads what the database holds, `look` asks git with no transaction open, `judge` makes
a `MergeVerdict` of the two, `store` keeps it and `read` gives it back. A Run with no stored
verdict is not judged: there is no third value. `ended_before` judges a Run that Completed without
reaching its Merge step, and `failed` one whose Merge step Failed, with `look_after_failure` where
no look had judged it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Engine
from sqlalchemy.orm import object_session
from sqlmodel import Session, col, select

from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.db import lock_out_other_changes
from cdeck.git import Git, GitError, MergeRefused, deleted_by_hand
from cdeck.workflows import findings, overruling, rendering, step_values
from cdeck.workflows.models import MERGE_STEP_TYPE, Attempt, Run, Step, last_reached, live

# The word a bare `<step>.<field>` stands for, by key.
WORDS = {"reviewed": "clean", "tested": "passed"}

# Steps that can't be carried out a second time: those of Child Runs.
_NOT_AGAIN = ("delegate", "join", "combine")

VerifyState = Literal["passed", "failed", "none"]


class ReviewCheck(BaseModel):
    """What one step named by `reviewed` came to."""

    step: str
    field: str
    value: str | None  # the word it gave; None where it gave none
    holds: bool
    # `said`: the word is one of those wanted; `never_ran`: it never had to run; `overruled`: you
    # overruled what still blocked; `not_said`: none of these.
    why: Literal["said", "never_ran", "overruled", "not_said"]


class TestCheck(BaseModel):
    """What the step named by `tested` came to."""

    step: str
    field: str
    value: str | None
    holds: bool
    # The commit its latest Attempt began on and left the branch at; None where it has none.
    commit: str | None


class FindingCounts(BaseModel):
    """The findings of all steps of the Run, by state, and how many you overruled."""

    open: int = 0
    fixed: int = 0
    rejected: int = 0
    deferred: int = 0
    overruled: int = 0


class CommitSince(BaseModel):
    commit: str
    subject: str


class MergeVerdict(BaseModel):
    """Whether the Run is ready to merge, and why not, for one commit."""

    ready: bool
    code: str | None = None  # why not, as a code; None where ready
    reason: str | None = None  # why not, in words; None where ready
    commit: str | None = None  # the commit the verdict holds for; None where there is none
    reviews: list[ReviewCheck] | None = None  # None: the Workflow names no review step
    test: TestCheck | None = None  # None: the Workflow names no test step
    verify: VerifyState = "none"  # the Verify commands of the Run
    # What came after the commit the first named review that ran looked at, oldest first; None
    # where that isn't known.
    commits_since_review: list[CommitSince] | None = None
    # Whether the default branch has commits the branch lacks, with no Conflict; None where that
    # was not looked at, or where there is one.
    default_moved_on: bool | None = None
    findings: FindingCounts = FindingCounts()
    changed_files: bool = False  # the Run reached a step that may change files
    ended_by_answer: bool = False  # your Answer at a Gate ended it before its Merge step


def conditions(definition: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """What `reviewed` or `tested` of a Merge step names, each as `{value, in}`."""
    written = definition.get(key)
    if written is None:
        return []
    return [
        {"value": one, "in": [WORDS[key]]} if isinstance(one, str) else one
        for one in (written if isinstance(written, list) else [written])
    ]


def watched(workflow: dict[str, Any]) -> set[str]:
    """The ids of the Steps whose Attempts record where the branch was as they began and ended."""
    from cdeck.workflows import files  # here: it imports the Step kinds, which import this

    return {
        condition["value"].split(".", 1)[0]
        for step in files.walk(workflow.get("steps", []))
        if step["type"] == MERGE_STEP_TYPE
        for key in WORDS
        for condition in conditions(step, key)
    }


@dataclass(frozen=True)
class Claims:
    """What the database holds of a Run that bears on its verdict."""

    reviews: tuple[ReviewCheck, ...] | None = None
    test: TestCheck | None = None  # `holds`: it said the word; `commit`: where it tested
    test_ran: bool = False
    test_left: str | None = None  # where the tested step's last Attempt left the branch
    test_blocked: str | None = None  # why a Retry does not run that step again, in words
    verify: VerifyState = "none"
    verified: frozenset[str] = frozenset()  # commits this Merge step's Verify commands passed on
    review_commit: str | None = None
    findings: FindingCounts = field(default_factory=FindingCounts)
    # The blocking findings still open in the list of each step named by `reviewed`.
    blocking: dict[str, int] = field(default_factory=dict)

    def test_holds(self, head: str, own: frozenset[str], checks_passed: bool | None) -> bool:
        """Whether `tested` holds for `head`. `own` are the commits the Merge step made itself,
        by `resolve` or `fix_checks`, which count as tested where its Verify commands or a GitHub
        check passed on them; `checks_passed` None says that the checks are yet to be read.
        """
        if self.test is None:
            return True
        if not self.test.holds:
            return False
        if head == self.test.commit or head in self.verified:
            return True
        return head in own and checks_passed is not False

    def problem(
        self, head: str, own: frozenset[str], checks_passed: bool | None
    ) -> tuple[str, str] | None:
        """The code and words of why `reviewed` or `tested` does not hold, if one does not."""
        wanting = [r for r in self.reviews or () if not r.holds]
        if wanting:
            return "merge_not_reviewed", " ".join(self._review_words(r) for r in wanting)
        if self.test_holds(head, own, checks_passed):
            return None
        words = self._test_words(head)
        if self.test_blocked and self.test_left not in (None, head):
            words += f" {self.test_blocked}"
        return "merge_not_tested", words

    def _test_words(self, head: str) -> str:
        assert self.test is not None
        step, name = self.test.step, f"{self.test.step}.{self.test.field}"
        if not self.test_ran:
            return f"The step {step!r} never ran."
        if not self.test.holds:
            said = "has no value" if self.test.value is None else f"is `{self.test.value}`"
            return f"`{name}` {said}."
        where = "" if self.test.commit is None else f" It tested {self.test.commit[:12]}."
        return f"{step!r} did not test {head[:12]}, the commit that would be merged.{where}"

    def _review_words(self, review: ReviewCheck) -> str:
        said = "has no value" if review.value is None else f"is `{review.value}`"
        words = f"`{review.step}.{review.field}` {said}"
        if count := self.blocking.get(review.step):
            words += f", with {count} blocking finding{'s' if count != 1 else ''} still open"
        return words + "."


def claims_of(db: Session, run: Run, definition: dict[str, Any], step_id: int | None) -> Claims:
    """What the Run's records say of `reviewed` and `tested` of its Merge step `definition`, whose
    record is `step_id` where it has one.
    """
    assert run.id is not None
    steps = live(
        db.exec(
            select(Step).where(Step.run_id == run.id).order_by(col(Step.position), col(Step.id))
        ).all()
    )
    attempts = list(
        db.exec(
            select(Attempt)
            .join(Step, col(Step.id) == col(Attempt.step_id))
            .where(Step.run_id == run.id, col(Step.replaced).is_(False))
            .order_by(col(Attempt.id))
        )
    )
    keys = {step.id: step.key for step in steps}
    latest = {keys[a.step_id]: a for a in attempts}
    reviewed = conditions(definition, "reviewed")
    tested = conditions(definition, "tested")
    reviews = tuple(_review(db, run, c, steps) for c in reviewed) if reviewed else None
    test, ran = _test(tested[0], steps, latest) if tested else (None, False)
    record, left, blocked = None, None, None
    if test is not None and ran:
        record = last_reached(steps, test.step)
        assert record is not None  # it has an Attempt
        attempt = latest[test.step]
        left = attempt.head_after if attempt.step_id == record.id else None
        blocked = _why_not_again(record, steps)
    seen = (latest.get(r.step) for r in reviews or ())
    verified = {
        a.verification["commit"]
        for a in attempts
        if a.step_id == step_id
        and a.verification is not None
        and a.verification.get("passed")
        and "commit" in a.verification
    }
    blocking = {r.step: findings.blocking_of(db, run, r.step) for r in reviews or ()}
    return Claims(
        blocking={key: len(found.open) for key, found in blocking.items() if found is not None},
        reviews=reviews,
        test=test,
        test_ran=ran,
        test_left=left,
        test_blocked=blocked,
        verify=_verify(keys, attempts),
        verified=frozenset(verified),
        review_commit=next((a.head_after for a in seen if a and a.head_after), None),
        findings=_counts(db, run),
    )


def _why_not_again(record: Step, steps: list[Step]) -> str | None:
    """Why a Retry of the Merge step does not run the tested Step again. `steps` are all the
    records that count.
    """
    if record.pass_number is not None:
        return (
            f"{record.key!r} is inside a Repeat, and a Retry does not run it again: merge by hand."
        )
    if any(s.type in _NOT_AGAIN and s.position > record.position for s in steps):
        return (
            f"A Retry does not run {record.key!r} again, as Child Runs were begun or combined "
            "after it: merge by hand."
        )
    return None


def _value_of(step: Step, name: str) -> str | None:
    if step.state != "succeeded" or not isinstance(step.output, dict):
        return None
    value = step.output.get(name)
    return None if value is None else rendering.as_text(value)


def _review(db: Session, run: Run, condition: dict[str, Any], steps: list[Step]) -> ReviewCheck:
    key, name = condition["value"].split(".", 1)
    if (last := last_reached(steps, key)) is None:
        return ReviewCheck(step=key, field=name, value=None, holds=True, why="never_ran")
    value = _value_of(last, name)
    check = {"step": key, "field": name, "value": value}
    if value is not None and step_values.matches(condition, [last]):
        return ReviewCheck(**check, holds=True, why="said")
    blocking = findings.blocking_of(db, run, key)
    if (
        value is not None
        and blocking is not None
        and blocking.step_id == last.id  # an older list says nothing of this verdict
        and not blocking.open
        # What you overruled, or your answer where the list had nothing left for it to take.
        and (blocking.overruled or overruling.answered_after(run.workflow, steps, last.position))
    ):
        return ReviewCheck(**check, holds=True, why="overruled")
    return ReviewCheck(**check, holds=False, why="not_said")


def _test(
    condition: dict[str, Any], steps: list[Step], latest: dict[str, Attempt]
) -> tuple[TestCheck, bool]:
    key, name = condition["value"].split(".", 1)
    last = last_reached(steps, key)
    attempt = latest.get(key)
    if last is None or attempt is None:
        return TestCheck(step=key, field=name, value=None, holds=False, commit=None), False
    value = _value_of(last, name)
    said = value is not None and bool(step_values.matches(condition, [last]))
    at = None
    if attempt.step_id == last.id and attempt.head_before == attempt.head_after:
        at = attempt.head_after
    return TestCheck(step=key, field=name, value=value, holds=said, commit=at), True


def _verify(keys: dict[int | None, str], attempts: Sequence[Attempt]) -> VerifyState:
    passed = {
        keys[a.step_id]: bool(a.verification["passed"])
        for a in attempts
        if a.verification is not None and "passed" in a.verification
    }
    if not passed:
        return "none"
    return "passed" if all(passed.values()) else "failed"


def _counts(db: Session, run: Run) -> FindingCounts:
    counts = {"open": 0, "fixed": 0, "rejected": 0, "deferred": 0, "overruled": 0}
    for one in findings.of_run(db, run):
        counts["overruled"] += len(one.overruled)
        for finding in one.findings:
            counts[finding["state"]] += 1
    return FindingCounts(**counts)


@dataclass(frozen=True)
class Looked:
    """What git says of the Task's branch now. All but `head` and `commits` is None where not
    asked for.
    """

    head: str | None = None
    problem: tuple[str, str] | None = None  # why the branch can't be looked at
    uncommitted: str | None = None
    conflict: tuple[str, str] | None = None
    default_moved_on: bool | None = None
    commits: list[CommitSince] | None = None


def look(
    git: Git,
    worktree: str | None,
    branch: str | None,
    review_commit: str | None,
    *,
    checks: bool = True,
) -> Looked:
    """cdeck's own checks that need no GitHub, and the commits since the review. Without
    `checks`, only the head and those commits. No transaction is open when this is called.
    """
    if worktree is None or branch is None:
        return Looked(problem=("merge_unavailable", "The Task has no Worktree branch."))
    if deleted_by_hand(worktree):
        return Looked(problem=("merge_unavailable", "The Worktree of this Task is gone."))
    try:
        head = git.branch_head(worktree, branch)
    except GitError as error:
        return Looked(problem=("merge_unavailable", f"Could not read the branch {branch}: {error}"))
    commits = commits_since(git, worktree, review_commit, head)
    if not checks:
        return Looked(head=head, commits=commits)
    uncommitted = git.unfinished_work(worktree)
    conflict = None
    try:
        if files := git.default_branch_conflicts(worktree, branch):
            listed = ", ".join(files[:5])
            conflict = ("merge_conflict", f"It conflicts with the default branch in {listed}.")
    except GitError as error:
        conflict = (
            "merge_unchecked",
            f"Could not tell whether it conflicts with the default branch: {error}",
        )
    moved = None
    try:
        default = git.merge_target_commit(worktree, branch)
        moved = bool(git.commits_between(worktree, head, default))
    except (GitError, MergeRefused):
        pass
    return Looked(head, None, uncommitted, conflict, moved, commits)


def task_head(
    git: Git,
    directory: str,
    branch: str | None,
    asked: dict[str, dict[str, str]] | None = None,
) -> str | None:
    """Where a Task's branch is in the Project's repository; None where it has none, or git can't
    say. `asked` keeps the branches of each repository read, so that git is asked for them once.
    """
    if branch is None:
        return None
    asked = {} if asked is None else asked
    if directory not in asked:
        try:
            asked[directory] = git.refs(directory)
        except GitError:
            asked[directory] = {}
    return asked[directory].get(f"refs/heads/{branch}")


def commits_since(
    git: Git, directory: str, old: str | None, new: str | None
) -> list[CommitSince] | None:
    if old is None or new is None:
        return None
    try:
        found = git.commits_since(directory, old, new)
    except GitError:
        return None
    return [CommitSince(commit=c, subject=s) for c, s in found]


def judge(
    claims: Claims,
    looked: Looked,
    *,
    accepted_head: str | None,
    own: frozenset[str] = frozenset(),
    checks_passed: bool = False,
    blocked: tuple[str, str] | None = None,
) -> MergeVerdict:
    """The verdict at a Merge step, for the commit `looked` found. `blocked` is why cdeck holds
    the merge back for a reason of its own, `accepted_head` where the Run's work left the branch.
    """
    head = looked.head
    problem = blocked or looked.problem
    if problem is None and looked.uncommitted is not None:
        problem = ("merge_worktree_dirty", f"The Worktree has work left: {looked.uncommitted}")
    if problem is None and accepted_head is None:
        problem = (
            "merge_branch_unknown",
            "Where the Run's work left the branch was not recorded.",
        )
    if problem is None and head != accepted_head:
        problem = (
            "merge_branch_moved",
            f"A commit was made since the Run's work: the branch was at {accepted_head[:12]} "
            f"and is at {(head or '')[:12]}.",
        )
    problem = problem or looked.conflict
    if problem is None and claims.verify == "failed":
        problem = ("verify_failed", "A Verify command did not pass.")
    if problem is None and head is not None:
        problem = claims.problem(head, own, checks_passed)
    return _verdict(claims, looked, problem, own, checks_passed)


def _verdict(
    claims: Claims,
    looked: Looked,
    problem: tuple[str, str] | None,
    own: frozenset[str] = frozenset(),
    checks_passed: bool = False,
) -> MergeVerdict:
    test = claims.test
    if test is not None:
        holds = looked.head is not None and claims.test_holds(looked.head, own, checks_passed)
        test = test.model_copy(update={"holds": holds})
    code, reason = problem or (None, None)
    return MergeVerdict(
        ready=problem is None,
        code=code,
        reason=reason,
        commit=looked.head,
        reviews=None if claims.reviews is None else list(claims.reviews),
        test=test,
        verify=claims.verify,
        commits_since_review=looked.commits,
        # Told as harmless, which it isn't where it conflicts or that couldn't be told.
        default_moved_on=None if looked.conflict is not None else looked.default_moved_on,
        findings=claims.findings,
    )


def store(db: Session, run: Run, verdict: MergeVerdict) -> None:
    """Keep the verdict, in the transaction that settles the Merge step or ends the Run."""
    from cdeck.workflows.runs import reached_file_changing_step  # here: it imports this module

    steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
    verdict = verdict.model_copy(
        update={"changed_files": reached_file_changing_step(db, run, steps)}
    )
    run.merge_verdict = verdict.model_dump(mode="json")
    db.add(run)


def read(run: Run) -> MergeVerdict | None:
    """The stored verdict of the Run; None where it is not judged. A verdict that is not ready
    always says why: a Merge step that Failed without words is given those of its failure.
    """
    if run.merge_verdict is None:
        return None
    verdict = MergeVerdict.model_validate(run.merge_verdict)
    if verdict.ready or verdict.reason:
        return verdict
    from cdeck.workflows.runs import FAILURE_TEXT  # here: it imports this module

    reason = FAILURE_TEXT.get(verdict.code or "", "The Merge step failed.")
    return verdict.model_copy(update={"reason": reason})


def failed(run: Run, step: Step) -> bool:
    """The Run Failed at its Merge step: it is not ready, with what the step failed for. True where
    no look had judged it, as it failed while it was at work: git is not asked under the write
    lock, so `look_after_failure` is then due once this is committed.
    """
    db = object_session(run)
    assert isinstance(db, Session)
    if run.parent_run_id is not None:
        return False
    verdict = read(run)
    unjudged = verdict is None
    if verdict is None:
        from cdeck.workflows.run_lookup import step_definition  # here: it imports this module

        claims = claims_of(db, run, step_definition(run, step), step.id)
        verdict = _verdict(claims, Looked(), None)
    verdict = verdict.model_copy(
        update={
            "ready": False,
            "code": step.failure_reason,
            "reason": step.failure_message,
        }
    )
    store(db, run, verdict)
    return unjudged


def look_after_failure(engine: Engine, git: Git, run_id: int) -> None:
    """Judge the branch of a Run whose Merge step Failed while it was at work, as it is now: the
    commit the verdict holds for, whether that was tested, and the commits since the review. A
    later commit then ends the verdict, as any other's. git is asked with no transaction open, and
    what another request made of the Run meanwhile is left alone.
    """
    from cdeck.workflows.run_lookup import step_definition  # here: it imports this module

    with Session(engine) as db:
        run = db.get(Run, run_id)
        if run is None or run.state != "failed" or (stored := run.merge_verdict) is None:
            return
        query = select(Step).where(Step.run_id == run_id, Step.type == MERGE_STEP_TYPE)
        step = next((s for s in live(db.exec(query).all()) if s.state == "failed"), None)
        if step is None:
            return
        claims = claims_of(db, run, step_definition(run, step), step.id)
        task = get_task(db, run.task_id)
        worktree, branch = task.worktree_path, task.worktree_branch
        db.commit()  # no transaction stays open while git is asked
        looked = look(git, worktree, branch, claims.review_commit, checks=False)
        lock_out_other_changes(db)
        db.refresh(run)
        if run.state != "failed" or run.merge_verdict != stored:
            return
        verdict = MergeVerdict.model_validate(stored)
        store(db, run, _verdict(claims, looked, (verdict.code or "", verdict.reason or "")))
        db.commit()


def ended_before(db: Session, git: Git, run: Run, *, by_answer: bool = False) -> None:
    """Judge a Run that Completed, where its Workflow has a Merge step that it did not reach:
    it is not ready, with the message of the Guard that stopped it, if one did. `by_answer`: your
    Answer at a Gate ended it, which a Guard of a Gate says by itself.
    """
    from cdeck.workflows import files

    if run.parent_run_id is not None or run.merge_verdict is not None:
        return
    merge = next(
        (s for s in files.walk(run.workflow["steps"]) if s["type"] == MERGE_STEP_TYPE), None
    )
    if merge is None:
        return
    db.flush()
    steps = live(
        db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))).all()
    )
    if any(s.type == MERGE_STEP_TYPE and s.state != "skipped" for s in steps):
        return  # it got there, as a Retry of a recorded merge does
    guarded = next((s for s in reversed(steps) if s.guard_message is not None), None)
    if guarded is not None:
        problem = ("stopped_by_guard", guarded.guard_message or "A Guard stopped the Run.")
        by_answer = by_answer or guarded.type == "gate"
    elif run.track_to is not None:
        problem = (
            "moved_to_track",
            f"The Run ended before its Merge step, as the Task moved to the {run.track_to} Track.",
        )
    else:
        problem = ("ended_before_merge", "The Run ended before its Merge step.")
    claims = claims_of(db, run, merge, None)
    task = get_task(db, run.task_id)
    directory = get_project(db, task.project_id).working_dir
    head = task_head(git, directory, task.worktree_branch)
    looked = Looked(head=head, commits=commits_since(git, directory, claims.review_commit, head))
    verdict = _verdict(claims, looked, problem)
    store(db, run, verdict.model_copy(update={"ended_by_answer": by_answer}))
