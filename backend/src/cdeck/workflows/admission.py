"""Admission: what holds a Queued Run's Agent step or Model step up, and starting it once nothing
does (ADR-0011, ADR-0034).

Free functions that take the `AgentSteps` context (ADR-0054).
"""

import logging
from collections import Counter
from functools import cache
from typing import Any, Literal

from sqlmodel import Session, col, select

from cdeck.board import backends
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.board.projects import get_project
from cdeck.board.task_lookup import get_task
from cdeck.board.turns import TurnTaken, turn_to_open
from cdeck.board.worktrees import needs_new_worktree
from cdeck.workflows import (
    local_steps,
    occupancy,
    plan_hold,
    queue_order,
    queue_wait,
    run_blockers,
    verify_rounds,
)
from cdeck.workflows.models import ATTEMPT_STEP_TYPES, Run, Step, WaitingFor
from cdeck.workflows.run_context import AgentSteps, AttemptToStart
from cdeck.workflows.run_lookup import (
    agent_of_step,
    attempt_definition,
    changes_files_of,
    limit_of,
    next_definition,
)
from cdeck.workflows.step_kinds import kind_for

logger = logging.getLogger(__name__)

# A count of places that a step takes one of: the cap on local Attempts, the Agent step ceiling,
# or, with its id, a Project's limit of one kind of step.
Places = tuple[Literal["local", "ceiling", "changing", "read_only"], int | None]


def queue(db: Session, run: Run, step: Step, waiting: tuple[WaitingFor, str | None]) -> bool:
    """Have the step wait for this. Whether that is new."""
    if (run.state, step.waiting_for, step.waiting_reset) == ("queued", *waiting):
        db.rollback()
        return False
    run.state = "queued"
    step.waiting_for, step.waiting_reset = waiting
    db.commit()
    return True


def try_to_start(ctx: AgentSteps, db: Session, run_id: int) -> None:
    """Start the Run's waiting step if it can be, as when it waited only for a Worktree."""
    try:
        db.expire_all()
        run = db.get(Run, run_id)
        step = ctx.waiting_step(db, run) if run is not None else None
        if run is not None and step is not None:
            start_waiting(ctx, db, run, step)
    except Exception:
        logger.exception("Starting the step of Run %s", run_id)
        db.rollback()


def start_waiting(ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
    """Start the Attempt that the Agent step or Model step waits to start, as soon as nothing
    holds it up: its Task has no Session, there is room under the cap that no Queued Run
    ahead of it could use and a step that changes files has its Task's Worktree, which is made
    now if it has none.
    Whether anything changed.
    """

    assert run.id is not None and step.id is not None
    if (kind := kind_for(step.type)).carried_out_at_look:
        return kind.look(
            ctx, db, run, step
        )  # its Attempt, if it has one, is started as it is carried out
    run_id, step_id, task_id = run.id, step.id, run.task_id
    definition = local_steps.carried_out_by(attempt_definition(run, step), step)
    failure: tuple[str, str] | None = None
    task = get_task(db, task_id)
    project = get_project(db, task.project_id)
    if (
        changes_files_of(definition)
        and project.parallel_sessions
        and needs_new_worktree(project, task)
        and waits_for(ctx, db, run, task, definition) is None
    ):
        try:
            ctx.make_worktree(db, task, run)
        except TurnTaken:
            db.rollback()
            return False  # whatever holds the Project's turn is through by the next look
        except RuleViolation as error:
            failure = (
                "base_unavailable" if error.reason == "base_unavailable" else "worktree_failed",
                error.message,
            )
    ctx.lock(db)
    db.refresh(run)
    db.refresh(step)
    attempts = ctx.attempts_of(db, step_id)
    if (
        run.state != "queued"
        or step.state != "running"
        or any(a.state == "running" for a in attempts)
    ):
        db.rollback()
        return False
    if failure is not None:
        ctx.fail(run, step, *failure)
    else:
        steps = list(
            db.exec(select(Step).where(Step.run_id == run_id).order_by(col(Step.position)))
        )
        ctx.launch(
            AttemptToStart(
                db,
                run,
                get_task(db, task_id),
                step,
                definition,
                steps,
                len(attempts) + 1,
                step.waiting_limits or {},
            )
        )
    if run.state == "queued":  # still held up
        if db.is_modified(step) or db.is_modified(run):  # for something else now
            db.commit()
            return True
        db.rollback()
        return False
    ctx.commit(db)
    return True


def waits_for(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    task: Task,
    definition: dict[str, Any],
    *,
    continuing=False,
) -> tuple[WaitingFor, str | None] | None:
    """What the Run's step (an Agent step or a Model step) waits for before it takes a place, as
    `held_up_by` gives it; None if it may take one now. The free places that Queued Runs ahead
    of it could use are theirs, so this one waits for the limit of its own kind when none is
    left over. Which are ahead of it is less for a Run `continuing` straight on from its last step
    (`queue_order.ahead_of`).
    """

    waiting = held_up_by(ctx, db, run, task, definition)
    if waiting is None and _runs_ahead_leave_no_place(
        ctx, db, run, task, definition, continuing=continuing
    ):
        return ("read_only_cap" if limit_of(definition) == "read_only" else "cap"), None
    return waiting


def _runs_ahead_leave_no_place(
    ctx: AgentSteps,
    db: Session,
    run: Run,
    task: Task,
    definition: dict[str, Any],
    *,
    continuing: bool,
) -> bool:
    """Whether the Queued Runs ahead of this one would, were they started in their order, leave
    its step no place under one of the counts it takes a place under.
    """
    wanted = _places_of(ctx, task, definition)
    free = cache(lambda places: _free_places(ctx, db, places))
    claimed: Counter[Places] = Counter()

    def has_room(places: list[Places]) -> bool:
        return all(claimed[p] < free(p) for p in places)

    for ahead in queue_order.ahead_of(db, run, continuing=continuing):
        theirs = _could_take(ctx, db, ahead)
        # One that those before it leave no room for takes none from this one.
        if theirs is not None and has_room(theirs):
            claimed.update(theirs)
            if not has_room(wanted):
                return True
    return False


def _places_of(ctx: AgentSteps, task: Task, definition: dict[str, Any]) -> list[Places]:
    """The counts a step of `task` with `definition` takes a place under: the cap on local
    Attempts alone, which is one for all Projects, or its Project's limit of its kind and then
    the Agent step ceiling, if one is set.
    """
    limit = limit_of(definition)
    if limit == "local":
        return [("local", None)]
    ceiling: list[Places] = [] if ctx.agent_step_ceiling is None else [("ceiling", None)]
    return [(limit, task.project_id), *ceiling]


def _free_places(ctx: AgentSteps, db: Session, places: Places) -> int:
    kind, project_id = places
    if kind == "local":
        # An Activity line being made holds a slot, so a Model step waits for at most one.
        taken = occupancy.running_step_count(db, local=True) + ctx.activity.in_flight()
        return backends.get_local_cap(db) - taken
    if kind == "ceiling":
        assert ctx.agent_step_ceiling is not None
        return ctx.agent_step_ceiling - occupancy.running_step_count(db)
    limit = ctx.read_only_step_limit if kind == "read_only" else ctx.agent_step_limit
    return limit - occupancy.running_step_count(
        db, changing=kind == "changing", project_id=project_id
    )


def _coming_definition(ctx: AgentSteps, db: Session, run: Run) -> dict[str, Any] | None:
    """The definition of the Agent step or Model step a Queued Run waits to start. For a Run
    freed from its Task's blockers that has not reached a Step yet, that is its first Step if
    it is one, so that a Run behind it, begun before the observer's next look, does not take
    the place it could use.
    """
    step = ctx.waiting_step(db, run)
    if step is not None:
        return local_steps.carried_out_by(attempt_definition(run, step), step)
    if run.state != "queued" or run.parent_run_id is not None:
        return None
    if not queue_wait.reached_no_step(db, run) or queue_wait.waits_for_task(db, run):
        return None
    first = next_definition(run.workflow["steps"], [])
    return first if first is not None and first["type"] in ATTEMPT_STEP_TYPES else None


def _could_take(ctx: AgentSteps, db: Session, run: Run) -> list[Places] | None:
    """The counts the Queued Run's step would take a place under, were it to start; None if
    something of its own keeps it from starting, or it is going to fail without taking one.
    """

    definition = _coming_definition(ctx, db, run)
    if definition is None:
        return None
    task = get_task(db, run.task_id)
    if held_up_by(ctx, db, run, task, definition) is not None:
        return None
    if changes_files_of(definition):
        project = get_project(db, task.project_id)
        if not project.parallel_sessions:
            return None  # it is going to fail, without taking a place
        # Its Worktree can't be made while something else holds the Project's turn. Where that
        # is cdeck making a Worktree for a Queued step, the Run is not passed meanwhile.
        if (
            needs_new_worktree(project, task)
            and turn_to_open(task.project_id).locked()
            and not ctx.is_making_worktree(task.project_id)
        ):
            return None
    return _places_of(ctx, task, definition)


def held_up_by(
    ctx: AgentSteps, db: Session, run: Run, task: Task, definition: dict[str, Any]
) -> tuple[WaitingFor, str | None] | None:
    """What an Agent step or Model step of the Run waits for, `blocker` (the Child Run it
    builds on has not Completed), `stopping`, `cap` (the Project's Agent step limit, for steps
    that change files), `read_only_cap` (the Project's Read-only step limit), `ceiling` (the
    Agent step ceiling across Projects), `session` or `plan_limit`, and for the last when the
    limit resets (UTC text); None if nothing holds it. A Run held up by its blocker takes no
    place and holds up no other. A Model step on a local Backend is held by the cap on local
    Attempts, not the Agent step limit or ceiling, and never by the Plan limits (ADR-0028).
    """

    local = limit_of(definition) == "local"
    if run_blockers.is_held_back(db, run):
        return "blocker", None
    if occupancy.has_stopping_step(db, task.id):  # first: the cap may well have room
        return "stopping", None
    for places in _places_of(ctx, task, definition):
        if _free_places(ctx, db, places) <= 0:
            full: dict[str, WaitingFor] = {"read_only": "read_only_cap", "ceiling": "ceiling"}
            return full.get(places[0], "cap"), None
    if ctx.session_holds(task):
        return "session", None
    if (
        ctx.plan_hold_percent is not None
        and not local
        and not verify_rounds.is_again_waiting(db, run)  # which starts no Agent
    ):
        agent = agent_of_step(run, definition)
        readings = plan_hold.current_readings(db, ctx.session_host, agent)
        if (reading := plan_hold.holding(readings, ctx.plan_hold_percent)) is not None:
            return "plan_limit", reading.resets_at.isoformat()
    return None
