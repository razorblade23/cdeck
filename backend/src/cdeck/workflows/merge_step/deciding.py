"""A Merge step (ADR-0042): merging the Task's branch through its Pull request, by the Project's
method, once the Project and the Tracks let it merge without you (`merge_permission`). It holds
back rather than guesses: anything
it can't tell, or doesn't like, Fails the step and leaves the branch as it is.

`Runs` carries the step out with no transaction open, since GitHub and git's network are asked
here, and writes what comes of it. This module decides: `facts_of` reads the board, `carry_out`
asks GitHub and git and says what the step comes to, `Skipped`, `Failed`, `Merged`, `Waiting` or
`Stopped`.

A step that waits for checks does so between `merging.prepare` and `merging.complete`: the branch
is pushed and its Pull request ready once, when the wait begins. A later look pushes and opens
nothing; it reads the checks and, once they allow it, assesses everything afresh just before
merging (a Merge step that waits looks at checks at most every `LOOK_EVERY`). A press of Merge
waits by the same rules (`judge`, which `board.merge_waiting` asks).
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board import merging
from cdeck.board.errors import DomainError, InvalidInput, RuleViolation, UpstreamFailure
from cdeck.board.models import as_utc
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.git import Git
from cdeck.github import FailedCheck, GitHub
from cdeck.workflows import branch_merging, merge_permission
from cdeck.workflows.combining import entries
from cdeck.workflows.merge_verdict import Claims
from cdeck.workflows.models import Run, Step

# Why a Skipped step was Skipped, by the code, in words for the Run page.
SKIP_TEXT = {
    "child_run": (
        "This is a Child Run: its work reaches the default branch through its Parent Run, so "
        "it merges nothing itself."
    ),
    "no_repo": "The Project has no GitHub repo, and a Run can't merge without one.",
    "switch_off": (
        "The Project does not let Runs merge without you (Let Runs merge without you is off), "
        "so nothing was merged. The Task waits To review: Merge it yourself."
    ),
    # Said after the Task and its Track (`Skipped.why`).
    "track_off": "Nothing was merged. The Task waits To review: Merge it yourself.",
    "untested": (
        "Nothing tested the commit that holds an Agent's Resolution: no Verify command ran on it "
        "and no GitHub check passed on it, so nothing was merged. The Resolution stays on the "
        "branch and the Task waits To review: look at it, then Merge it yourself."
    ),
    "left_out": (
        "A Combine step before this one left out a Child Task that is not in Done, or one that "
        "was Cancelled, so nothing was merged. Look at what was left out, then Merge it yourself."
    ),
}

# A step asks GitHub about its checks no oftener than this.
LOOK_EVERY = timedelta(seconds=15)
# No check has appeared this long after the wait began: there are none, and the step goes on.
NO_CHECK_AFTER = timedelta(seconds=60)
# A wait that has lasted this long is given up.
GIVE_UP_AFTER = timedelta(minutes=60)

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
    held: merge_permission.Refusal | None  # why the work may not merge without you, if not
    method: str
    branch: str | None
    wait_for_checks: bool  # read as the step begins, and kept for the attempt
    left_out: bool  # an earlier Combine step of the Run left a Child Task out
    accepted_head: str | None  # where the Task's branch was after the Run's last file change
    fix_checks: bool = False  # the step has a `fix_checks` block (ADR-0048)
    fix_rounds: int = 0  # the most rounds of fixing failed checks the step may use
    fixes: tuple[dict[str, Any], ...] = ()  # one entry for each round that pushed a commit
    fix_commit: str | None = None  # the commit a round left, to be pushed and its checks awaited
    resolve_rounds: int | None = None  # of the `resolve` block (ADR-0068); None without it
    resolved: tuple[dict[str, Any], ...] = ()  # the Resolutions of the rounds so far
    # What any Merge step or press resolved for the Task, in this Run or another.
    resolutions: branch_merging.TaskResolutions = branch_merging.TaskResolutions()
    worktree: str | None = None
    claims: Claims = Claims()  # what `reviewed` and `tested` come to (ADR-0073)
    made_before: tuple[str, ...] = ()  # the step's own commits from before a Retry

    @property
    def may_fix(self) -> bool:
        """Whether a failed check starts another round."""
        return self.fix_checks and len(self.fixes) < self.fix_rounds

    @property
    def own_commits(self) -> frozenset[str]:
        """The commits the step made itself, by `resolve` or `fix_checks`, before a Retry too."""
        made = commits_made(self.fixes, self.resolved)
        return made | frozenset(self.made_before) | self.claims.verified


def commits_made(
    fixes: tuple[dict[str, Any], ...], resolved: tuple[dict[str, Any], ...]
) -> frozenset[str]:
    """The commits these rounds left, as a Merge step's output lists them."""
    made = [f.get("commit") for f in fixes] + [r.get("merge_commit") for r in resolved]
    return frozenset(c for c in made if c is not None)


def made_by(step: Step) -> list[str] | None:
    """What a Retry keeps of the step before it clears the output: every commit of its own."""
    held = step.output or {}
    made = commits_made(tuple(held.get("fixes") or []), tuple(held.get("resolved") or []))
    return sorted(made | frozenset(step.made_before or ())) or None


@dataclass(frozen=True)
class Skipped:
    reason: str  # a code of SKIP_TEXT
    output: dict[str, Any] | None = None  # of a step that had pushed by then
    why: str = ""  # of `track_off`, which Task and Track, said before the reason's words

    @property
    def text(self) -> str:
        return f"{self.why} {SKIP_TEXT[self.reason]}".lstrip()


def held_back(held: merge_permission.Refusal) -> Skipped:
    return Skipped(held.code, why=held.why)


@dataclass(frozen=True)
class Failed:
    code: str
    message: str | None


@dataclass(frozen=True)
class Merged:
    merged: merging.Merged
    output: dict[str, Any]  # the Pull request's URL, the head, the merge commit and the method


@dataclass(frozen=True)
class Wait:
    """What a step that waits for checks kept: the Pull request and the commit it pushed, by what
    method it merges, when the wait began and whether a check was seen then.
    """

    url: str
    head: str
    method: str
    started_at: datetime
    seen: bool
    fixes: tuple[dict[str, Any], ...] = ()  # those of the rounds so far, carried to the output
    resolved: tuple[dict[str, Any], ...] = ()  # and the Resolutions


@dataclass(frozen=True)
class Waiting:
    """The checks are not in: the step waits, with this kept (`Wait`'s fields)."""

    wait: Wait

    @property
    def output(self) -> dict[str, Any]:
        return {
            "pull_request": self.wait.url,
            "head": self.wait.head,
            "method": self.wait.method,
            "fixes": list(self.wait.fixes),
            "resolved": list(self.wait.resolved),
        }


@dataclass(frozen=True)
class Resolve:
    """The default branch conflicts, and that is all that fails the step, where a round of
    resolving may follow (ADR-0068): the step begins one from `head`, where the Task's branch is.
    """

    branch: str
    worktree: str
    head: str


@dataclass(frozen=True)
class Fix:
    """A check failed where a round of fixing may follow (ADR-0048): the step stops waiting, and
    keeps the failing checks for the Agent's prompt and the commit they failed on. Which Attempt
    follows, and what it leaves, is `fixing`'.
    """

    wait: Wait
    checks: tuple[FailedCheck, ...]

    @property
    def output(self) -> dict[str, Any]:
        return {
            "pull_request": self.wait.url,
            "head": self.wait.head,
            "method": self.wait.method,
            "fixes": list(self.wait.fixes),
            "resolved": list(self.wait.resolved),
            "fixing": {
                "checks": [
                    {
                        "name": c.name,
                        "step": c.step,
                        "url": c.url,
                        **({"job": c.job} if c.job else {}),
                    }
                    for c in self.checks
                ],
                "from": self.wait.head,
                "waits": True,  # for its Attempt to start
                "commit": None,  # what the Attempt left, once it has
            },
        }


@dataclass(frozen=True)
class Stopped:
    """The Run ended meanwhile, by a Cancel: nothing was merged."""


Outcome = Skipped | Failed | Merged | Waiting | Fix | Resolve | Stopped

# Asked again just before something is written to GitHub: None if the step may go on, else the
# outcome it comes to now (the Run was ended, or the work may no longer merge without you).
Recheck = Callable[[], Skipped | Stopped | None]
Clock = Callable[[], datetime]


def facts_of(
    db: Session,
    run: Run,
    step: Step,
    fix_rounds: int | None = None,
    resolve_rounds: int | None = None,
) -> Facts:
    """Read the board for a Merge step. `fix_rounds` is the most rounds of fixing failed checks
    its `fix_checks` allows, None for a step without that block. The caller ends the transaction
    before anything slow.
    """
    assert run.id is not None
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    earlier = list(
        db.exec(
            select(Step)
            .where(
                Step.run_id == run.id,
                col(Step.position) < step.position,
                col(Step.replaced).is_(False),
            )
            .order_by(col(Step.position))
        )
    )
    held = step.output or {}
    fixes = tuple(f for f in held.get("fixes") or [] if isinstance(f, dict))
    left = (held.get("fixing") or {}).get("commit")
    fix_commit = left if isinstance(left, str) else None
    # The commit the latest round left is where the branch is meant to be, not where the Run's
    # work left it.
    fixed_at = fix_commit or (fixes[-1].get("commit") if fixes else None)
    resolved = tuple(r for r in held.get("resolved") or [] if isinstance(r, dict))
    if resolved and step.end_commit is not None:
        # A Resolution, and each round of fixing after it, notes its commit there: the newest.
        fixed_at = step.end_commit
    return Facts(
        task_id=task.id,
        is_child_run=run.parent_run_id is not None,
        repo=project.github_repo,
        held=merge_permission.refusal(db, project, task),
        method=project.merge_method,
        branch=task.worktree_branch,
        worktree=task.worktree_path,
        wait_for_checks=project.wait_for_checks,
        left_out=any(_left_out(s) for s in earlier),
        accepted_head=fixed_at or accepted_head(earlier, step),
        fix_checks=fix_rounds is not None,
        fix_rounds=fix_rounds or 0,
        fixes=fixes,
        fix_commit=fix_commit,
        resolve_rounds=resolve_rounds,
        resolved=resolved,
        resolutions=branch_merging.task_resolutions(db, task.id),
        made_before=tuple(step.made_before or ()),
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
    # A Child Task left out blocks the verdict, so it is said before what only a Track forbids.
    if facts.held is not None and facts.held.code != "track_off":
        return held_back(facts.held)
    if facts.left_out:
        return Skipped("left_out")
    return None if facts.held is None else held_back(facts.held)


def carry_out(
    db: Session,
    git: Git,
    github: GitHub,
    facts: Facts,
    run_id: int,
    recheck: Recheck,
    now: Clock,
    wait: Wait | None = None,
    before_push: Recheck | None = None,
) -> Outcome:
    """What a Merge step comes to. Whether the step is Skipped is the caller's to have asked
    (`skip_of`). No transaction is open when this is called or when it returns. `wait` is what a
    step that waits for checks kept: given, this is a later look, which pushes and opens nothing.
    `before_push` is the `recheck` asked just before the branch is pushed, from when on nothing is
    put back (ADR-0068).

    An answer that the head was merged already comes first: a Retry after the user merged by hand,
    or after a merge whose answer was lost, merges nothing again.
    """
    if wait is not None:
        return _look_again(db, git, github, facts, run_id, recheck, now, wait)
    found = _assess(db, git, github, facts, run_id)
    if not isinstance(found, merging.Assessment):
        return found
    if found.merged is None:
        failure = _failure_of(found, facts)
        if isinstance(failure, Failed):
            return failure
        # Before anything is resolved or pushed: nothing is merged that is not good.
        if (unready := _unready(facts, found.head, None)) is not None:
            return unready
        if failure is not None:
            return failure
    if (stop := (before_push or recheck)()) is not None:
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
    if prepared.merged is None and facts.wait_for_checks:
        # The checks of the very commit that is pushed, which are read after the push.
        assert found.repo is not None
        began = Wait(
            prepared.url,
            prepared.head,
            prepared.method,
            now(),
            seen=False,
            fixes=facts.fixes,
            resolved=facts.resolved,
        )
        verdict = judge(github, found.repo, began, now(), facts.fix_checks, facts.may_fix)
        if not isinstance(verdict, Go):
            return verdict
        return _merge(git, github, facts, found, prepared, recheck, verdict.passed)
    return _merge(git, github, facts, found, prepared, recheck)


def _assess(
    db: Session, git: Git, github: GitHub, facts: Facts, run_id: int
) -> merging.Assessment | Failed | Skipped:
    """Everything about the branch, afresh: the assessment, or what the step comes to for want
    of one.
    """
    try:
        found = merging.assess(
            db,
            git,
            github,
            facts.task_id,
            own_run=run_id,
            read_checks=False,
            pull_request_only=True,
        )
    except UpstreamFailure as error:
        return Failed("merge_github_unavailable", error.message)
    except DomainError as error:
        return Failed("merge_unavailable", error.message)
    return found if found.available else Skipped("no_repo")


def _merge(
    git: Git,
    github: GitHub,
    facts: Facts,
    found: merging.Assessment,
    prepared: merging.Prepared,
    recheck: Recheck,
    checks_passed: bool = False,
) -> Stopped | Skipped | Failed | Merged:
    """Merge, once the Run, the switch and the Tracks are asked again, on every path: the push and
    the wait for checks took time. GitHub's refusal Fails the step. A commit that holds a
    Resolution and that nothing tested is left to the user (ADR-0068).
    """
    if (stop := recheck()) is not None:
        return stop
    resolved = facts.resolved
    if prepared.merged is None and facts.resolutions.made:
        assert found.worktree is not None and facts.branch is not None
        tested = branch_merging.tested(
            git, found.worktree, facts.branch, prepared.head, facts.resolutions, checks_passed
        )
        if tested is False:
            return Skipped(
                "untested",
                {
                    "pull_request": prepared.url,
                    "head": prepared.head,
                    "method": prepared.method,
                    "fixes": list(facts.fixes),
                    "resolved": list(resolved),
                },
            )
        if tested and checks_passed:
            resolved = tuple(
                {**r, "tested": "checks"} if r["tested"] is None else r for r in resolved
            )
    if prepared.merged is None and (unready := _unready(facts, prepared.head, checks_passed)):
        return unready
    try:
        merged = merging.complete(github, facts.task_id, found, prepared)
    except DomainError as error:
        return Failed("merge_refused", error.message)
    return Merged(merged, output_of(merged, facts.fixes, resolved))


def _unready(facts: Facts, head: str | None, checks_passed: bool | None) -> Failed | None:
    """What fails the step because `reviewed` or `tested` does not hold for `head`; `checks_passed`
    None where the checks are yet to be read.
    """
    found = facts.claims.problem(head or "", facts.own_commits, checks_passed)
    return None if found is None else Failed(*found)


@dataclass(frozen=True)
class Go:
    """The checks allow the merge. `passed`: one of them succeeded, and none failed; False where
    none appeared, or all were skipped or neutral.
    """

    passed: bool


def failed_checks_message(failed: tuple[FailedCheck, ...]) -> str:
    """ "Failed:" and a line for each failing check: its name, its failing step in brackets and the
    URL of its page, where GitHub gives them. No line starts with a space or ends with a full stop,
    so a URL copied from it is clean.
    """
    lines = []
    for check in failed:
        line = check.name
        if check.step:
            line += f" ({check.step})"
        if check.url:
            line += f": {check.url}"
        lines.append(line)
    return "\n".join(["Failed:", *lines])


def judge(
    github: GitHub,
    repo: str,
    wait: Wait,
    at: datetime,
    fix_checks: bool = False,
    may_fix: bool = False,
) -> Go | Failed | Waiting | Fix:
    """Read the checks of the pushed commit and say what they come to at `at`: the checks are
    read first and the 60 minutes applied after, so checks that passed while cdeck was down count.
    With `fix_checks` (ADR-0048) a failed check ends the wait only once none is still running; if
    the 60 minutes run out while some still run, the step Fails and no round starts. A check that
    was seen and is gone is not none. Checks that passed count once the time for one to appear is
    over: a quick one passes before a slower one is there. Where a round of fixing may follow
    (`may_fix`) and nothing is still running, the failed checks are given back to start it
    instead of failing.
    """
    checks = merging.read_commit_checks(github, repo, wait.head)
    age = at - as_utc(wait.started_at)
    if checks is None:  # GitHub could not be asked: asked again at the next look
        if age >= GIVE_UP_AFTER:
            return Failed("merge_checks_unread", None)
        return Waiting(wait)
    if checks.state == "failed":
        failure = Failed("merge_check_failed", failed_checks_message(checks.failed))
        if fix_checks and checks.running:
            if age < GIVE_UP_AFTER:
                return Waiting(replace(wait, seen=True))
            return failure  # the wait is spent: no round starts
        if may_fix:
            return Fix(wait, checks.failed)
        return failure
    if checks.state == "passed" and age >= NO_CHECK_AFTER:
        return Go(passed=checks.succeeded)  # before that, another check may not have appeared yet
    seen = wait.seen or checks.state != "none"
    if checks.state == "none" and not seen and age >= NO_CHECK_AFTER:
        return Go(passed=False)  # none appeared: there is no CI
    if age >= GIVE_UP_AFTER:
        return Failed("merge_checks_timeout", None)
    return Waiting(replace(wait, seen=seen))


def _look_again(
    db: Session,
    git: Git,
    github: GitHub,
    facts: Facts,
    run_id: int,
    recheck: Recheck,
    now: Clock,
    wait: Wait,
) -> Outcome:
    """A later look of a step that waits: the Run, the switch and the Tracks, then whether it was
    merged by hand, then the checks. Once they allow it, everything that may have changed
    meanwhile is assessed afresh and the step merges, or Fails on what it finds.
    """
    if (stop := recheck()) is not None:
        return stop
    assert facts.repo is not None and facts.branch is not None
    if (by_hand := _merged_by_hand(github, facts, wait)) is not None:
        return by_hand
    verdict = judge(github, facts.repo, wait, now(), facts.fix_checks, facts.may_fix)
    if not isinstance(verdict, Go):
        return verdict
    found = _assess(db, git, github, facts, run_id)
    if isinstance(found, Failed) and found.code == "merge_github_unavailable":
        if now() - as_utc(wait.started_at) >= GIVE_UP_AFTER:
            return found
        return Waiting(wait)  # asked again at the next look
    if not isinstance(found, merging.Assessment):
        return found
    if found.merged is None and (failure := _moved_while_waiting(found, facts, wait)) is not None:
        return failure
    try:
        # Nothing is pushed or opened again: only a merge made meanwhile is told of by `prepare`.
        if found.merged is not None:
            prepared = merging.prepare(git, github, facts.task_id, found, wait.method)
        else:
            prepared = merging.Prepared(wait.url, wait.head, wait.method, None)
    except DomainError as error:
        return Failed("merge_refused", error.message)
    return _merge(git, github, facts, found, prepared, recheck, verdict.passed)


def _merged_by_hand(github: GitHub, facts: Facts, wait: Wait) -> Merged | None:
    assert facts.repo is not None and facts.branch is not None
    pull = merging.read_back(github, facts.repo, facts.branch, wait.url)
    if pull is None or pull.head_commit != wait.head:
        return None
    done = merging.Merged(pull.url, wait.head, wait.method, pull.merge_commit, pull)
    return Merged(done, output_of(done, wait.fixes, wait.resolved))


def _moved_while_waiting(
    found: merging.Assessment, facts: Facts, wait: Wait
) -> Failed | Resolve | None:
    """What changed since the commit was pushed and its checks were awaited. A round of resolving
    begins only where nothing else fails the step.
    """
    failure = _failure_of(found, facts)
    if isinstance(failure, Failed):
        return failure
    if found.head != wait.head:
        return Failed(
            "merge_branch_moved",
            f"It was at {wait.head[:12]} when the checks were awaited and is at "
            f"{(found.head or '')[:12]}.",
        )
    pull = found.pull_request
    if pull is None:
        return Failed("merge_refused", "The Pull request is no longer open.")
    if pull.head_commit != wait.head:
        return Failed(
            "merge_branch_moved",
            f"On GitHub the branch is at {pull.head_commit[:12]}, not at {wait.head[:12]}.",
        )
    return failure


@dataclass(frozen=True)
class Stored:
    """What a Merge step's stored output holds: its Pull request, the head, the method and, once
    it merged, the merge commit.
    """

    url: str
    head: str
    method: str
    merge_commit: str | None
    fixes: tuple[dict[str, Any], ...] = ()
    resolved: tuple[dict[str, Any], ...] = ()


def stored_output(output: dict[str, Any] | None) -> Stored | None:
    """The one reader of a Merge step's output; None unless it holds a Pull request, a head and a
    method (a step that has not pushed yet has none).
    """
    found = output or {}
    url, head, method = found.get("pull_request"), found.get("head"), found.get("method")
    if not (isinstance(url, str) and isinstance(head, str) and isinstance(method, str)):
        return None
    commit = found.get("merge_commit")
    fixes = tuple(f for f in found.get("fixes") or [] if isinstance(f, dict))
    resolved = tuple(r for r in found.get("resolved") or [] if isinstance(r, dict))
    return Stored(url, head, method, commit if isinstance(commit, str) else None, fixes, resolved)


def output_of(
    merged: merging.Merged,
    fixes: tuple[dict[str, Any], ...] = (),
    resolved: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    return {
        "pull_request": merged.url,
        "head": merged.head,
        "merge_commit": merged.merge_commit,
        "method": merged.method,
        "fixes": list(fixes),  # one entry for each round of fixing failed checks that pushed
        "resolved": list(resolved),  # one for each Conflict an Agent resolved
    }


def _failure_of(found: merging.Assessment, facts: Facts) -> Failed | Resolve | None:
    """The first thing found that Fails the step, if any; the branch's head is looked at after
    what git and GitHub said of the branch, as a Retry may be what moves it. A Conflict begins a
    round of resolving where the step may have one and nothing else fails it (ADR-0068).
    """
    conflict = next((f for f in found.findings if f.code == "conflict"), None)
    if conflict is None or facts.resolve_rounds is None:
        return _first_failure(found, facts)
    if protected := branch_merging.only_yours(list(conflict.files)):
        return Failed("merge_conflict", branch_merging.only_yours_message(protected))
    others = replace(found, findings=tuple(f for f in found.findings if f.code != "conflict"))
    if (failure := _first_failure(others, facts)) is not None:
        return failure
    if len(facts.resolved) >= facts.resolve_rounds:
        spent = branch_merging.rounds_spent_message(len(facts.resolved))
        return Failed("merge_conflict", f"{_words(conflict)} {spent}")
    assert found.branch and found.worktree and found.head
    return Resolve(found.branch, found.worktree, found.head)


def _first_failure(found: merging.Assessment, facts: Facts) -> Failed | None:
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


def _words(finding: merging.Finding) -> str:
    if finding.detail and finding.code in _DETAIL_LABEL:
        return f"{_DETAIL_LABEL[finding.code]}: {finding.detail}."
    return finding.message


FIXED, CANNOT_FIX, ASKING = "fixed", "cannot_fix", "asking"

# What the Agent gives back. Every field is required and no other allowed, which Codex insists on.
OUTPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["outcome", "summary", "reason", "questions"],
    "properties": {
        "outcome": {"type": "string", "enum": [FIXED, CANNOT_FIX, ASKING]},
        "summary": {
            "type": "string",
            "description": "What was wrong and what you changed to fix it. Empty if you could not.",
        },
        "reason": {
            "type": "string",
            "description": "Why the failed checks can't be fixed. Empty otherwise.",
        },
        "questions": {
            "type": "string",
            "description": "Leave empty: nobody can answer questions here.",
        },
    },
}


def agent_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """The Merge step as its Attempts are carried out: an Agent step that changes files, with the
    settings of its `fix_checks` (but for `rounds`) and cdeck's own output schema. cdeck writes
    the prompt of each.
    """
    settings = {k: v for k, v in definition["fix_checks"].items() if k != "rounds"}
    return {
        **settings,
        "id": definition["id"],
        "type": "agent",
        "changes_files": True,
        "output": OUTPUT,
    }
