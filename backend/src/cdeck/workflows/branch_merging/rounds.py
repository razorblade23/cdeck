"""A round of resolving a Task's Conflict with the default branch (ADR-0068): the default branch is
merged into the Task's branch, an Agent that can't ask resolves the Conflict, cdeck commits, and
the Verify commands of the Step's `resolve:` run, with their rounds.

Nothing here pushes or merges, or decides whether to: the Step that carries the rounds does, and
says what becomes of it through its Step kind's hooks. A round under way is the Step's
`combining`, as that of any merging step, so that Cancel, failure and a restart put the branch back
by the same code (`branch`). Its flags say what comes next: `waits` for the resolving Attempt's
place, `open` without an Attempt for a Verify round's, `rebuild` for an Accept; a record with none
of them holds only Resolutions that are done.
"""

from dataclasses import replace
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import Project, Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.git import BranchNotRestored, Git, GitError, MergeRefused, OpenConflict
from cdeck.workflows import (
    admission,
    checks,
    delegating,
    files,
    rendering,
    task_text,
    verify_rounds,
    verifying,
)
from cdeck.workflows.branch_merging import branch, conflicts, resolutions, resolving
from cdeck.workflows.branch_merging.record import (
    CombineMerge,
    Combining,
    Kept,
    combining_of,
    merge_of,
    resolution_of,
    set_combining,
    set_merge,
)
from cdeck.workflows.combining import work_run
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.run_context import AgentSteps, AttemptToStart, Look
from cdeck.workflows.run_lookup import attempt_definition, last_attempt

# The most Tasks of the default branch's side that the Agent is told of, the newest first.
TOLD_TASKS = 20

CONFLICT = "merge_conflict"


def only_yours(paths: list[str]) -> list[str]:
    """Those of the paths, from the top of the repository, that no Agent may resolve: Agent
    configuration, at the top or nested, and what is under `.github/` (ADR-0068).
    """
    return [p for p in paths if checks.is_protected(p) or p.split("/", 1)[0] == ".github"]


def only_yours_message(paths: list[str], what: str = "It") -> str:
    return (
        f"{what} conflicts in files no Agent may write: {', '.join(paths)}. "
        "Only you can resolve them."
    )


def rounds_spent_message(count: int, then: str = "") -> str:
    rounds = f"{count} round{'s' if count != 1 else ''}"
    return f"It was resolved in {rounds}, as many as `resolve:` allows{then}."


def under_way(step: Step) -> bool:
    """Whether a round is under way with no Attempt that runs or commands that do."""
    at = combining_of(step)
    return at is not None and (
        at.waits or at.open or at.rebuild is not None or at.doing is not None
    )


def waits_to_start(step: Step) -> bool:
    """Whether the round waits for a place, to start an Attempt."""
    at = combining_of(step)
    return at is not None and (at.waits or step.waiting_for is not None)


def begin(step: Step, branch_name: str, worktree: str, head: str) -> None:
    """Begin a round from `head`, where the Task's branch is. The record of an earlier round of the
    Step is kept, with where the branch was before the first of them.
    """
    at = combining_of(step) or Combining(
        branch=branch_name,
        worktree=worktree,
        start=head,
        left_at=head,
        merges=[],
        combined=[],
        left_out=[],
        waits=True,
        open=False,
        resolved=[],
        seen=[],
    )
    set_combining(step, replace(at, worktree=worktree, waits=True))


def leave(ctx: AgentSteps, step: Step) -> None:
    """The Step ends with nothing more to be done to the branch, as when it is Skipped: what is
    finished stays on it, and a round that is not is put back.
    """
    at = combining_of(step)
    if at is None:
        return
    if at.doing is not None and not at.open:  # cdeck stopped as it merged
        try:
            _take_back(ctx.git, step)
        except GitError:  # the put-back says why it can't
            branch.put_back_cancelled(ctx, step)
    elif at.open or at.rebuild is not None:
        branch.put_back_cancelled(ctx, step)
    set_combining(step, None)


def carry_on(ctx: AgentSteps, db: Session, run: Run, step: Step, look: Look) -> bool:
    """Carry the round under way on from wherever it has got to, as the Run is looked at: start
    its Attempt, or that of a Verify round, once there is a place, or put back onto the branch what
    an Accept took. Whether anything changed.
    """
    if not ctx.relock(db, run, step, look):
        return False
    try:
        return _carry_on(ctx, db, run, step, look)
    except branch.BadCombine as error:
        ctx.fail(run, step, error.reason, str(error))
    except BranchNotRestored as error:
        ctx.fail(run, step, "branch_not_restored", str(error))
    except GitError as error:
        ctx.fail(run, step, "worktree_failed", str(error))
    ctx.commit(db)
    return True


def _held(step: Step) -> Combining:
    at = combining_of(step)
    assert at is not None
    return at


def _carry_on(ctx: AgentSteps, db: Session, run: Run, step: Step, look: Look) -> bool:
    task = get_task(db, run.task_id)
    project = get_project(db, task.project_id)
    if not project.parallel_sessions or task.worktree_path is None:
        ctx.fail(run, step, "worktree_failed", "The Task has no Worktree to resolve in.")
        ctx.commit(db)
        return True
    set_combining(step, replace(_held(step), worktree=task.worktree_path))
    if _held(step).rebuild is not None:
        return _put_back_accepted(ctx, db, run, step, look)
    if _held(step).doing is not None:  # cdeck stopped as it merged
        _take_back(ctx.git, step)
    if verify_rounds.due(db, step) or verify_rounds.again_due(db, step):
        return _start_verifying(ctx, db, run, step, task)
    return _start_resolving(ctx, db, run, step, task, look)


def _take_back(git: Git, step: Step) -> None:
    """End the merge that was left open, or drop the one that was made, as cdeck stopped before it
    recorded it: it is made again.
    """
    at = _held(step)
    assert at.doing is not None and at.left_at is not None
    git.abort_merge(at.worktree, at.doing)
    tip = git.refs(at.worktree).get(f"refs/heads/{at.branch}")
    if tip not in (None, at.left_at) and (
        git.merge_made(at.worktree, tip, at.left_at, at.doing) == tip
    ):
        git.put_back(at.worktree, at.left_at, at.branch)
    set_combining(step, replace(at, doing=None, open=False))


def _check_where_left(ctx: AgentSteps, step: Step) -> None:
    """Raises `BadCombine` if the branch is not where cdeck left it, or files it noted have changed,
    and from then on leaves both alone: nothing of the user's is ever dropped.
    """
    at = _held(step)
    moved = branch.not_checked_out(ctx.git, at) or branch.moved_off(ctx.git, at)
    if moved is not None:
        set_combining(step, replace(at, open=False))
        raise branch.BadCombine("merge_branch_moved", moved)
    if (changed := branch.files_changed(ctx.git, at)) is not None:
        set_combining(step, replace(at, open=False))
        raise branch.BadCombine("merge_worktree_dirty", changed)


def _start_verifying(ctx: AgentSteps, db: Session, run: Run, step: Step, task: Task) -> bool:
    """Start the Verify round that is due, or the Verify commands an Accept is to run again, once
    there is a place for them.
    """
    _check_where_left(ctx, step)
    definition = attempt_definition(run, step)
    if (waiting := admission.waits_for(ctx, db, run, task, definition)) is not None:
        files_as_left = _held(step).left_files or ctx.git.files_tree(_held(step).worktree)
        set_combining(step, replace(_held(step), waits=False, left_files=files_as_left))
        return admission.queue(db, run, step, waiting)
    again = verify_rounds.again_due(db, step) is not None
    last = last_attempt(db, step.id)
    assert last is not None
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    # Commands run again are those of the Attempt that has them; a round is one of its own.
    number = last.number + 1
    set_combining(step, replace(_held(step), waits=False))
    ctx.launch(AttemptToStart(db, run, task, step, definition, steps, number, dict(last.limits)))
    if step.waiting_for is not None or not again:  # commands that run again have no Agent
        round_launched(ctx.git, step)
    else:
        set_combining(step, replace(_held(step), left_files=None))
    ctx.commit(db)
    return True


def _start_resolving(
    ctx: AgentSteps, db: Session, run: Run, step: Step, task: Task, look: Look
) -> bool:
    """Merge the default branch, as fetched now, into the Task's branch and start the Attempt that
    resolves the Conflict, once there is a place for it. Where the merge meets no Conflict after
    all, it is taken back, which uses up no round, and the Step looks at the branch afresh.
    """
    project = get_project(db, task.project_id)
    agent = attempt_definition(run, step)
    if (waiting := admission.waits_for(ctx, db, run, task, agent)) is not None:
        return admission.queue(db, run, step, waiting)
    worktree, branch_name, directory = task.worktree_path, _held(step).branch, project.working_dir
    assert worktree is not None
    local = project.github_repo is None
    db.commit()  # no transaction stays open while the default branch is fetched
    # With no GitHub repo the default branch is what a Local merge goes into (ADR-0050), which is
    # not always where a new Worktree would start.
    if local:
        commit = ctx.git.merge_target_commit(worktree, branch_name)
    else:
        commit = ctx.git.default_base(directory)
    name = _default_name(ctx.git, worktree, branch_name)
    if not ctx.relock(db, run, step, look):
        return False
    if _held(step).clean == commit:
        raise branch.BadCombine(
            CONFLICT,
            f"git reports a Conflict of {branch_name} with {name}, and yet merges them cleanly.",
        )
    _check_where_left(ctx, step)
    if (unfinished := ctx.git.unfinished_work(worktree)) is not None:
        raise branch.BadCombine(
            "merge_worktree_dirty", f"The Worktree of {branch_name}: {unfinished}"
        )
    merge = {"commit": commit, "child_branch": name, "entry": {}}
    if not branch.save(
        ctx, db, run, step, look, merges=[merge], doing=commit, waits=False, open=False
    ):
        return False
    into = _held(step).left_at
    assert into is not None
    conflict = ctx.git.leave_conflict_open(worktree, commit)
    if conflict is None:
        ctx.git.put_back(worktree, into, branch_name)
        set_combining(step, replace(_held(step), doing=None, clean=commit))
        ctx.commit(db)
        return True
    set_combining(step, replace(_held(step), open=True))  # so that a failure ends the merge
    if protected := only_yours(conflict.paths):
        what = f"Merging {name} into {branch_name}"
        raise branch.BadCombine(CONFLICT, only_yours_message(protected, what))
    conflicts.start_resolving(
        ctx,
        db,
        run,
        step,
        task,
        agent,
        merge,
        conflict,
        lambda: _told(ctx.git, db, run, task, directory, name, conflict),
    )
    ctx.commit(db)
    return True


def _default_name(git: Git, worktree: str, branch_name: str) -> str:
    try:
        return git.merge_target(worktree, branch_name).branch
    except (GitError, MergeRefused):
        return "the default branch"


def _told(
    git: Git,
    db: Session,
    run: Run,
    task: Task,
    directory: str,
    name: str,
    conflict: OpenConflict,
) -> conflicts.Told:
    """What the Agent is told: this Task's text and summary, and those of the Tasks of the Project
    with a recorded merge that the default branch holds and the Task's branch did not.
    """
    text = task_text.held(db, run)
    # A Run you asked to resolve a Conflict did none of a Task's work, so it says nothing of it.
    if (done := work_run(db, task.id)) is not None and (summary := delegating.summary_of(db, done)):
        text += f"\n\nWhat was done, as its Agent summed it up:\n{summary}"
    query = (
        select(Task)
        .where(Task.project_id == task.project_id, Task.id != task.id)
        .where(col(Task.merge_commit).is_not(None))
        .order_by(col(Task.merged_pull_request_at).desc(), col(Task.id).desc())
    )
    entries: list[dict[str, Any]] = []
    told: list[resolving.Child] = []
    # Read once, however long the Project's history: what the default branch holds and it did not.
    brought = git.commits_between(directory, conflict.into, conflict.commit)
    for other in db.exec(query):
        if other.merge_commit not in brought:
            continue
        theirs = work_run(db, other.id)
        entries.append(
            {
                "index": len(entries),
                "task_id": other.id,
                "run_id": theirs.id if theirs else None,
                "issue_number": theirs.issue_number if theirs else other.issue_number,
                "title": (theirs.issue_title or theirs.task_title) if theirs else other.title,
                "commit": other.merge_commit,
            }
        )
        if theirs is not None:
            told.append(
                resolving.Child(task_text.held(db, theirs), delegating.summary_of(db, theirs))
            )
        else:
            heading = f"Task T-{other.number}"
            told.append(
                resolving.Child(
                    rendering.task_text(heading, other.title, other.body, None, None, None), None
                )
            )
        if len(entries) == TOLD_TASKS:
            break
    return conflicts.Told(
        resolving.Merge(conflict_branch(task), name, gate=False, asking=False),
        resolving.Context(
            "The Task",
            text,
            [],
            told,
            no_onto="The work of the Task above, which the branch holds.",
            no_merged="cdeck knows of no Task behind these changes.",
        ),
        [],
        entries,
    )


def conflict_branch(task: Task) -> str:
    assert task.worktree_branch is not None
    return task.worktree_branch


# --- an Attempt ends, and its Verify commands ---------------------------------------------------


def resolution_taken(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    step: Step,
    attempt: Attempt,
    output: dict[str, Any],
    found: Any,
) -> None:
    """Commit the merge the Attempt resolved and, where the block has Verify commands, start them
    on that commit, on the same Attempt; or fail the step.
    """
    conflicts.take_resolution(ctx, run, step, attempt, output, found, CONFLICT)
    if step.state != "running":
        return
    definition = attempt_definition(run, step)
    if files.verify_of(definition) is None:
        return
    set_combining(step, replace(_held(step), open=True, pinned=True))
    attempt.state = "running"
    verifying.start(ctx, run, step, attempt, definition)


def round_fixed(ctx: AgentSteps, project: Project, step: Step) -> None:
    """A Verify round's Attempt ended well, and the commands run again: the branch is to stay
    where the Attempt left it while they do.
    """
    at = _held(step)
    tip = branch.tip_of(ctx.git, project.working_dir, at.branch)
    set_combining(step, replace(at, left_at=tip, pinned=True))


def round_launched(git: Git, step: Step) -> None:
    """A Verify round was launched. Its Attempt is at work and may move the branch; or, where it
    waits for a place, nothing of cdeck's runs, and the files are noted as they are left.
    """
    at = combining_of(step)
    if at is None:
        return
    if step.waiting_for is None:
        set_combining(step, replace(at, pinned=False, left_files=None))
    elif at.left_files is None:
        set_combining(step, replace(at, left_files=git.files_tree(at.worktree)))


def verified(ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt) -> str | None:
    """The Verify commands passed: note the commit they passed on, which is done with. None, with
    the step failed, if the branch is not at that commit.
    """
    project = get_project(db, get_task(db, run.task_id).project_id)
    at = _held(step)
    tip = branch.tip_of(ctx.git, project.working_dir, at.branch)
    if tip != at.left_at or tip is None:
        set_combining(step, replace(at, open=False))
        ctx.fail(
            run,
            step,
            "merge_branch_moved",
            f"{at.branch} is at {tip or 'no commit'}, not at {at.left_at}, where the Verify "
            "commands began.",
        )
        return None
    assert attempt.verification is not None
    attempt.verification = {**attempt.verification, "commit": tip}
    set_combining(step, replace(at, open=False, pinned=False))
    return tip


def keep(ctx: AgentSteps, db: Session, run: Run, step: Step, attempt: Attempt, note: str) -> None:
    """Keep what an Accept needs where the Step is to fail only because refs changed, after the
    Verify commands or a Verify round: the commits from where the branch is put back to, up to
    where it is now, with the latest Resolution.
    """
    at = combining_of(step)
    if at is None:
        return
    merge: CombineMerge | None = None
    for earlier in sorted(ctx.attempts_of(db, step.id), key=lambda a: a.number):
        if resolution_of(earlier) is not None:
            merge = merge_of(earlier)
    if merge is None or merge.resolution is None:
        return
    resolution = merge.resolution
    project = get_project(db, get_task(db, run.task_id).project_id)
    try:
        tip = branch.tip_of(ctx.git, project.working_dir, at.branch)
        assert tip is not None
        ctx.git.keep_commits(
            at.worktree, tip, at.put_back_target, str(resolutions.pack_of(attempt))
        )
    except (GitError, branch.BadCombine):
        return
    after = replace(
        at,
        left_at=at.put_back_target,
        open=False,
        pinned=False,
        waits=False,
        doing=None,
        rebuild=tip,
        resolved=[r for r in at.resolved if r["merge_commit"] != resolution["merge_commit"]],
    )
    set_merge(
        attempt, replace(merge, resolution=None, kept=Kept(after, note, resolution=resolution))
    )


def _put_back_accepted(ctx: AgentSteps, db: Session, run: Run, step: Step, look: Look) -> bool:
    """Put what was Accepted back onto the branch; the Verify commands then run again."""
    attempt = last_attempt(db, step.id)
    assert attempt is not None
    if not resolutions.rebuild(ctx, db, run, step, look):
        return False
    at = _held(step)
    step.end_commit = at.left_at
    list_resolutions(step)
    if files.verify_of(attempt_definition(run, step)) is not None:
        verify_rounds.ask_again(attempt, retried=False)
        set_combining(step, replace(at, waits=True, open=True, pinned=True))
    ctx.commit(db)
    return True


def list_resolutions(step: Step) -> list[str]:
    """Have the step's output list, as `resolved`, the Resolutions its record holds, after those it
    lists already: the files, the others changed, the merge commit and how it was tested, which is
    for the step to say. Their merge commits, in order.
    """
    output = step.output or {}
    listed = {r["merge_commit"]: r for r in output.get("resolved") or []}
    for resolution in entries_of(step):
        listed.setdefault(
            resolution["merge_commit"],
            {
                "files": resolution["files"],
                "other_files": resolution["other_files"],
                "merge_commit": resolution["merge_commit"],
                "tested": None,
            },
        )
    step.output = {**output, "resolved": list(listed.values())}
    return list(listed)


def resolutions_of(attempts: list[Attempt]) -> list[str]:
    """The merge commits of the Resolutions the Attempts made, or kept for an Accept."""
    found = (resolution_of(attempt) for attempt in attempts)
    return list(dict.fromkeys(r["merge_commit"] for r in found if r is not None))


def entries_of(step: Step) -> list[dict[str, Any]]:
    """The Resolutions the Step's record holds."""
    at = combining_of(step)
    return [] if at is None else list(at.resolved)
