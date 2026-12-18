"""The Gate of a Combine step (ADR-0029, ADR-0038): finishing the step after its last merge, and
settling the Gate cdeck adds where an Agent resolved a Conflict.

Where nothing was resolved, or a Gate has shown what was, the step succeeds with its result. Where
an Agent resolved something no Gate has shown, the Run waits At a Gate that lists the Resolutions,
and the Answer settles it: `go` takes the branch as it is, `no` puts it back and fails the step.
Here too is what the Run page shows of that Gate, and where the branch is as the Gate is answered.

This module may import `combine_branch` and `combine_resolutions`, and no other Combine module;
`combine_steps` imports it. Free functions that take the `Runs` instance where they carry the Run
on, and only the git Protocol where git is all they use.
"""

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.models import Task, utcnow
from cdeck.board.projects import get_project
from cdeck.board.session_guards import live_task_ids
from cdeck.board.task_lookup import get_task
from cdeck.git import Git, deleted_by_hand
from cdeck.workflows import combine_branch, resolving
from cdeck.workflows.combine_record import Combining, combining_of, set_combining
from cdeck.workflows.combining import entry_text
from cdeck.workflows.models import Run, Step

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs


def _gates_of(db: Session, step: Step) -> list[Step]:
    """The Gates cdeck added for the Combine step, oldest first."""
    gates = db.exec(
        select(Step)
        .where(Step.run_id == step.run_id, Step.type == "gate")
        .order_by(col(Step.position))
    )
    return [gate for gate in gates if (gate.definition or {}).get("combine") == step.key]


def note_of_refusal(db: Session, step: Step) -> str | None:
    """The note the user gave with the last Answer at a Gate of the Combine step, where that was
    `no`; None if there was none.
    """
    answered = [gate.output for gate in _gates_of(db, step) if gate.output]
    last = answered[-1] if answered else {}
    return (last.get("note") or None) if last.get("answer") == resolving.NO else None


def finish(runs: "Runs", db: Session, run: Run, step: Step, task: Task, gate: bool = True) -> None:
    """Carry the Run on after the last merge, or hold it At the Gate cdeck adds where an Agent
    resolved something, unless the merge is one that no `gate` follows. Till its `go` the step has
    no result, so nothing can read one.
    """
    at = combining_of(step)
    assert at is not None and run.id is not None
    step.clear_waiting()
    # A Resolution that no Gate has shown always gets one, also where a Retry found it on the
    # branch, and one that a Gate showed does not.
    if not gate or all(resolution["merge_commit"] in at.seen for resolution in at.resolved):
        succeed(runs, db, run, step, task, at.left_at)
        return
    shown = [resolution["merge_commit"] for resolution in at.resolved]
    set_combining(step, replace(at, seen=[*at.seen, *shown]))  # from the moment the Gate is there
    steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
    key = resolving.gate_key(step.key)
    # A Retry after a `no` may bring another, and the one answered stays.
    before = sum((s.definition or {}).get("combine") == step.key for s in steps)
    if before:
        key = f"{key}:{before + 1}"
    gate = Step(
        run_id=run.id,
        key=key,
        position=len(steps),
        type="gate",
        definition={
            "id": key,
            "type": "gate",
            "message": resolving.gate_message(at.branch, at.resolved),
            "answers": [resolving.GO, resolving.NO],
            "combine": step.key,
            "branch": at.branch,
            "start": at.start,
            "floor": at.floor,
            "shown": shown,
            "left_at": at.left_at,
            "resolutions": [
                {"merge_commit": resolution["merge_commit"], **resolution["shown"]}
                for resolution in at.resolved
                if "shown" in resolution  # not in one made before cdeck kept them
            ],
        },
    )
    db.add(gate)
    step.state = "waiting"
    runs._wait_at_gate(db, run, gate)


def succeed(runs: "Runs", db: Session, run: Run, step: Step, task: Task, tip: str | None) -> None:
    """Give the step its result, with the branch at `tip`, and begin the Run's next step."""
    at = combining_of(step)
    assert at is not None
    step.output = {
        "combined": at.combined,
        "left_out": at.left_out,
        "branch": at.branch,
        "tip": tip,
        "resolved": [resolving.result_entry(resolution) for resolution in at.resolved],
    }
    set_combining(step, None)
    step.state, step.finished_at = "succeeded", utcnow()
    run.state = "running"
    runs._begin_next(db, run, task)


def settle_gate(runs: "Runs", db: Session, run: Run, gate: Step, combine_key: str) -> None:
    """Carry the Run on after the Answer at the Gate of a Combine step: `go` gives the step its
    result, `no` puts the branch back and fails the step. Raises as `_tip_to_keep` does where `go`
    is refused, with the Gate still to answer.
    """
    step = db.exec(
        select(Step).where(Step.run_id == run.id, Step.key == combine_key, Step.state == "waiting")
    ).one()
    at = combining_of(step)
    assert at is not None
    if (gate.output or {}).get("answer") == resolving.GO:
        task = get_task(db, run.task_id)
        tip = _tip_to_keep(runs, db, task, at)
        keep_where_branch_is(runs, db, run, gate)
        succeed(runs, db, run, step, task, tip)
    else:
        keep_where_branch_is(runs, db, run, gate)
        runs._fail_step(
            run, step, "combine_conflict", "You answered no to how the Agent resolved that."
        )


def _tip_to_keep(runs: "Runs", db: Session, task: Task, at: Combining) -> str:
    """Where the branch of the Combine step is, which `go` takes as it is. Raises RuleViolation
    while a Session is open on the Task, if the Worktree, where it is still there, has work that
    is not on the branch, or if the branch no longer holds the work of every combined child, and
    UpstreamFailure if the Sessions or the branch can't be read.
    """
    if runs._session_host is not None and task.id in live_task_ids(runs._session_host):
        raise RuleViolation(
            "session_open",
            "A Session is open on this Task and may still change its files. End it, then "
            "answer go.",
        )
    branch = at.branch
    if task.worktree_path is not None and not deleted_by_hand(task.worktree_path):
        unfinished = runs._git.unfinished_work(task.worktree_path)
        if unfinished is not None:
            raise RuleViolation(
                "worktree_dirty",
                f"The Worktree of {branch}: {unfinished} go takes only what is committed on "
                "the branch. Commit the changes or remove them, then answer go.",
            )
    directory = get_project(db, task.project_id).working_dir
    try:
        tip = combine_branch.tip_of(runs._git, directory, branch)
    except combine_branch.BadCombine as error:
        raise UpstreamFailure("git_unavailable", str(error)) from error
    if tip is None:
        raise RuleViolation("branch_gone", f"There is no branch {branch} any more.")
    missing = [
        f"{entry_text(entry)} ({entry['commit'][:8]})"
        for entry in at.combined
        if not runs._git.commit_contains(directory, tip, entry["commit"])
    ]
    if missing:
        raise RuleViolation(
            "child_commit_missing",
            f"{branch} no longer holds the commit of every combined Child Task. Missing: "
            f"{', '.join(missing)}.",
        )
    return tip


def shows_resolutions(step: Step) -> bool:
    """Whether the Step is the Gate of a Combine step and holds what an Agent resolved."""
    return resolving.is_gate_key(step.key) and "resolutions" in (step.definition or {})


def resolutions_at(runs: "Runs", db: Session, run: Run, step: Step) -> dict[str, Any] | None:
    """What the Gate of a Combine step shows of the Conflicts an Agent resolved, None for any
    other Step: `resolutions`, `left_at`, the commit cdeck left the branch at, `tip`, where the
    branch is now or was when the Gate was answered (None if it is gone), and `moved`, whether
    that is elsewhere. `moved` is None where that can't be told.
    """
    if not shows_resolutions(step):
        return None
    definition = step.definition or {}
    since = (
        _where_branch_is(runs._git, db, run, definition)
        if step.state == "waiting"
        else {"tip": definition.get("tip"), "moved": definition.get("moved")}
    )
    return {"resolutions": definition["resolutions"], "left_at": definition["left_at"], **since}


def _where_branch_is(git: Git, db: Session, run: Run, definition: dict[str, Any]) -> dict[str, Any]:
    """Where the branch of a Gate's Combine step is now, and whether that is elsewhere."""
    task = get_task(db, run.task_id)
    try:
        tip = combine_branch.tip_of(
            git, get_project(db, task.project_id).working_dir, definition["branch"]
        )
    except combine_branch.BadCombine:
        return {"tip": None, "moved": None}
    return {"tip": tip, "moved": tip != definition["left_at"]}


def keep_where_branch_is(runs: "Runs", db: Session, run: Run, gate: Step) -> None:
    """Note on the Gate that is being answered what it said of the branch, which goes on."""
    if shows_resolutions(gate):
        definition = gate.definition or {}
        gate.definition = {**definition, **_where_branch_is(runs._git, db, run, definition)}
