"""Admission: what holds a Queued Run's Agent step or Model step up, and starting it once nothing
does (ADR-0011, ADR-0034).

Free functions that take the `Runs` instance, as in `run_children`.
"""

import logging
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from cdeck.board import backends
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.board.turns import TurnTaken, turn_to_open
from cdeck.board.worktrees import needs_new_worktree
from cdeck.db import lock_out_other_changes
from cdeck.workflows import (
    local_steps,
    occupancy,
    plan_hold,
    queue_wait,
    run_blockers,
    verify_rounds,
)
from cdeck.workflows.models import ATTEMPT_STEP_TYPES, Run, Step, WaitingFor, in_start_order

if TYPE_CHECKING:
    from cdeck.workflows.runs import Runs

logger = logging.getLogger(__name__)


def try_to_start(runs: "Runs", db: Session, run_id: int) -> None:
    """Start the Run's waiting step if it can be, as when it waited only for a Worktree."""
    try:
        db.expire_all()
        run = db.get(Run, run_id)
        step = runs._waiting_step(db, run) if run is not None else None
        if run is not None and step is not None:
            start_waiting(runs, db, run, step)
    except Exception:
        logger.exception("Starting the step of Run %s", run_id)
        db.rollback()


def start_waiting(runs: "Runs", db: Session, run: Run, step: Step) -> bool:
    """Start the Attempt that the Agent step or Model step waits to start, as soon as nothing
    holds it up: its Task has no Session, there is room under the cap that no older Queued
    Run could use and a step that changes files has its Task's Worktree, which is made now if
    it has none.
    Whether anything changed.
    """
    from cdeck.workflows.runs import (  # here: `runs` imports this module
        _attempt_definition,
        _changes_files,
    )

    assert run.id is not None and step.id is not None
    if step.type == "combine":  # its Attempt is started as it is carried out
        from cdeck.workflows import combine_steps  # here: it imports this module

        return combine_steps.carry_out_combine_step(runs, db, run, step)
    if step.type == "blockers":  # likewise, for the Conflicts of a Child Run's blockers
        from cdeck.workflows import blockers_steps  # here: it imports this module

        return blockers_steps.carry_out(runs, db, run, step)
    if step.type == "merge":  # likewise: its round's Attempt is started as it is carried out
        return runs._carry_out_merge_step(db, run, step)
    run_id, step_id, task_id = run.id, step.id, run.task_id
    definition = local_steps.carried_out_by(_attempt_definition(run, step), step)
    failure: tuple[str, str] | None = None
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    if (
        _changes_files(definition)
        and project.parallel_sessions
        and needs_new_worktree(project, task)
        and waits_for(runs, db, run, task, definition) is None
    ):
        try:
            runs._make_worktree(db, task, run)
        except TurnTaken:
            db.rollback()
            return False  # whatever holds the Project's turn is through by the next look
        except RuleViolation as error:
            failure = (
                "base_unavailable" if error.reason == "base_unavailable" else "worktree_failed",
                error.message,
            )
    lock_out_other_changes(db)
    runs._forget_what_is_due()
    db.refresh(run)
    db.refresh(step)
    attempts = runs._attempts_of(db, step_id)
    if (
        run.state != "queued"
        or step.state != "running"
        or any(a.state == "running" for a in attempts)
    ):
        db.rollback()
        return False
    if failure is not None:
        runs._fail_step(run, step, *failure)
    else:
        steps = list(
            db.exec(select(Step).where(Step.run_id == run_id).order_by(col(Step.position)))
        )
        runs._launch(
            db,
            run,
            get_task(db, task_id),
            step,
            definition,
            steps,
            len(attempts) + 1,
            step.waiting_limits or {},
        )
    if run.state == "queued":  # still held up
        if db.is_modified(step) or db.is_modified(run):  # for something else now
            db.commit()
            return True
        db.rollback()
        return False
    db.commit()
    runs._do_what_is_due()
    return True


def waits_for(
    runs: "Runs", db: Session, run: Run, task: Task, definition: dict[str, Any], *, continuing=False
) -> tuple[WaitingFor, str | None] | None:
    """What the Run's step (an Agent step or a Model step) waits for before it takes a place, as
    `held_up_by` gives it; None if it may take one now. A free place that an older Queued Run
    could use is that Run's, so this one waits for the limit of its own kind too, unless it is
    `continuing` straight on from its last step.
    """
    from cdeck.workflows.runs import _limit_of  # here: `runs` imports this module

    waiting = held_up_by(runs, db, run, task, definition)
    if (
        waiting is None
        and not continuing
        and _older_run_could_start(runs, db, run, task, definition)
    ):
        return ("read_only_cap" if _limit_of(definition) == "read_only" else "cap"), None
    return waiting


def _older_run_could_start(
    runs: "Runs", db: Session, run: Run, task: Task, definition: dict[str, Any]
) -> bool:
    """Whether a Queued Run ahead of this one could use a free place that this one would
    otherwise take: it competes for it, under the same limit in their shared Project, under
    the ceiling, or on local Backends.
    """
    query = select(Run).where(Run.state == "queued", col(Run.id) < run.id)
    for older in db.exec(in_start_order(query)):
        if _could_start(runs, db, older) and _compete(runs, db, older, task, definition):
            return True
    return False


def _compete(runs: "Runs", db: Session, older: Run, task: Task, definition: dict[str, Any]) -> bool:
    """Whether the older Queued Run, were it to start, would leave a step of `task` with
    `definition` no place.
    """
    from cdeck.workflows.runs import _limit_of  # here: `runs` imports this module

    older_task = get_task(db, older.task_id)
    older_definition = _coming_definition(runs, db, older)
    limit = _limit_of(definition)
    older_limit = _limit_of(older_definition) if older_definition else None
    if limit == "local" or older_limit == "local":
        return limit == older_limit  # the local cap is one for all Projects, and its own
    if older_limit is None:
        return False
    if (
        older_limit == limit
        and older_task.project_id == task.project_id
        and (
            occupancy.running_step_count(
                db, changing=limit == "changing", project_id=task.project_id
            )
            + 1
            >= _limit_of_kind(runs, limit)
        )
    ):
        return True
    return (
        runs._agent_step_ceiling is not None
        and occupancy.running_step_count(db) + 1 >= runs._agent_step_ceiling
    )


def _limit_of_kind(runs: "Runs", limit: str) -> int:
    return runs._read_only_step_limit if limit == "read_only" else runs._agent_step_limit


def _coming_definition(runs: "Runs", db: Session, run: Run) -> dict[str, Any] | None:
    """The definition of the Agent step or Model step a Queued Run waits to start. For a Run
    freed from its Task's blockers that has not reached a Step yet, that is its first Step if
    it is one, so that a younger Run begun before the observer's next look does not take the
    place it could use.
    """
    # here, and not at the top: `runs` imports this module
    from cdeck.workflows.runs import _attempt_definition, _next_definition

    step = runs._waiting_step(db, run)
    if step is not None:
        return local_steps.carried_out_by(_attempt_definition(run, step), step)
    if run.state != "queued" or run.parent_run_id is not None:
        return None
    if not queue_wait.reached_no_step(db, run) or queue_wait.waits_for_task(db, run):
        return None
    first = _next_definition(run.workflow["steps"], [])
    return first if first is not None and first["type"] in ATTEMPT_STEP_TYPES else None


def _could_start(runs: "Runs", db: Session, run: Run) -> bool:
    """Whether nothing of its own keeps the Queued Run's step from starting."""
    from cdeck.workflows.runs import _changes_files  # here: `runs` imports this module

    definition = _coming_definition(runs, db, run)
    if definition is None:
        return False
    task = get_task(db, run.task_id)
    if held_up_by(runs, db, run, task, definition) is not None:
        return False
    if not _changes_files(definition):
        return True
    project = get_project(db, task.project_id)
    if not project.parallel_sessions:
        return False  # it is going to fail, without taking a place
    # Its Worktree can't be made while something else holds the Project's turn. Where that is
    # cdeck making a Worktree for a Queued step, the Run is not passed meanwhile.
    return not (
        needs_new_worktree(project, task)
        and turn_to_open(task.project_id).locked()
        and task.project_id not in runs._making_worktrees
    )


def held_up_by(
    runs: "Runs", db: Session, run: Run, task: Task, definition: dict[str, Any]
) -> tuple[WaitingFor, str | None] | None:
    """What an Agent step or Model step of the Run waits for, `blocker` (the Child Run it
    builds on has not Completed), `stopping`, `cap` (the Project's Agent step limit, for steps
    that change files), `read_only_cap` (the Project's Read-only step limit), `ceiling` (the
    Agent step ceiling across Projects), `session` or `plan_limit`, and for the last when the
    limit resets (UTC text); None if nothing holds it. A Run held up by its blocker takes no
    place and holds up no other. A Model step on a local Backend is held by the cap on local
    Attempts, not the Agent step limit or ceiling, and never by the Plan limits (ADR-0028).
    """
    from cdeck.workflows.runs import _agent_of_step, _limit_of  # here: `runs` imports this module

    limit = _limit_of(definition)
    local = limit == "local"
    if run_blockers.is_held_back(db, run):
        return "blocker", None
    if occupancy.has_stopping_step(db, task.id):  # first: the cap may well have room
        return "stopping", None
    if local:
        # An Activity line being made holds a slot, so a Model step waits for at most one.
        taken = occupancy.running_step_count(db, local=True) + runs.activity.in_flight()
        if taken >= backends.get_local_cap(db):
            return "cap", None
    else:
        taken = occupancy.running_step_count(
            db, changing=limit == "changing", project_id=task.project_id
        )
        if taken >= _limit_of_kind(runs, limit):
            return ("read_only_cap" if limit == "read_only" else "cap"), None
        if (
            runs._agent_step_ceiling is not None
            and occupancy.running_step_count(db) >= runs._agent_step_ceiling
        ):
            return "ceiling", None
    if runs._session_holds(task):
        return "session", None
    if (
        runs._plan_hold_percent is not None
        and not local
        and not verify_rounds.is_again_waiting(db, run)  # which starts no Agent
    ):
        agent = _agent_of_step(run, definition)
        readings = plan_hold.current_readings(db, runs._session_host, agent)
        if (reading := plan_hold.holding(readings, runs._plan_hold_percent)) is not None:
            return "plan_limit", reading.resets_at.isoformat()
    return None
