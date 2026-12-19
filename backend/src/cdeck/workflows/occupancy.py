"""Where Agent steps are running, which the rules for Sessions, Worktrees, Projects and the engine
ask about (ADR-0011, ADR-0012). Imports only the models and the record of an Attempt, so that any
of them can.

A cancelled step counts as running until it has stopped, which is when its supervisor has gone.
That is looked into at each asking, so what it held up is free as soon as it has stopped, whether
or not the observer has looked since. A Combine step whose branch is yet to be put back (ADR-0038)
goes on stopping until it is, so that nobody gets to work on a half-made merge.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.errors import RuleViolation
from cdeck.board.models import Task
from cdeck.workflows import records
from cdeck.workflows.models import UNFINISHED_RUN_STATES, Attempt, Run, Step, StoppingAgent
from cdeck.workflows.step_kinds import kind_of, merging_types


def unfinished_task_ids(db: Session) -> set[int]:
    """The ids of the Tasks that have an unfinished Run."""
    query = select(Run.task_id).where(col(Run.state).in_(UNFINISHED_RUN_STATES))
    return set(db.exec(query))


def merge_step_holds(db: Session, task_id: int) -> bool:
    """Whether the Task's unfinished Run has a Merge step that is running, waiting for checks
    included, or has merged. A Sync must then leave the Task alone: moving it to Done would
    Cancel the Run, which finishes the Task itself once it has ended (ADR-0042).
    """
    query = (
        select(Step.id)
        .join(Run, col(Run.id) == Step.run_id)
        .where(
            Run.task_id == task_id,
            col(Run.state).in_(UNFINISHED_RUN_STATES),
            col(Step.type).in_(merging_types()),
            col(Step.state).in_(("running", "succeeded")),
        )
    )
    return db.exec(query).first() is not None


def is_stopping(agent: StoppingAgent) -> bool:
    """Whether the supervisor of the cancelled step is still there."""
    return records.supervisor_alive(agent.supervisor_pid, Path(agent.directory))


def _any_stopping(db: Session, *where) -> bool:
    return any(is_stopping(agent) for agent in db.exec(select(StoppingAgent).where(*where)))


def changes_files(definition: dict[str, Any]) -> bool:
    """Whether the Step may change files: an Agent step does unless it says not, and a Model step,
    which has no tools, never does. So does the Agent of a Combine step that has one (ADR-0038),
    which is asked only of a step with an Attempt: without one it takes no place.
    """
    if (kind := kind_of(definition["type"])) is not None:
        return kind.changes_files(definition)
    if (
        definition["type"] == "blockers"
    ):  # a Child Run's Agent that resolves its blockers' Conflicts
        return True
    if definition["type"] == "combine":
        return "resolve" in definition
    return definition["type"] == "agent" and definition.get("changes_files", True)


def step_changes_files(step: Step, run: Run) -> bool:
    if step.definition is not None:
        return changes_files(step.definition)
    # A Step recorded with no definition: the one in the Run's copy of the Workflow.
    return any(
        changes_files(found) for found in _walk(run.workflow["steps"]) if found["id"] == step.key
    )


def _walk(steps: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for step in steps:
        yield step
        if step["type"] == "condition":
            for branch in (*step["cases"].values(), step["otherwise"]):
                yield from _walk(branch)


def running_step_count(
    db: Session,
    *,
    local: bool = False,
    changing: bool | None = None,
    project_id: int | None = None,
) -> int:
    """How many steps are running, those still stopping among them: Agent steps and Model steps
    on Claude, or with `local`, Attempts on local Backends, which have a cap of their own
    (ADR-0028). Of those on Claude, `changing` counts only the steps that change files, which the
    Agent step limit is for, if True, and only the read-only ones, which have a limit of their
    own, if False; None counts both, as the ceiling does (ADR-0035). With `project_id`, only those
    of Tasks in that Project; without, across all Projects.
    """
    on_backend = col(Attempt.backend).is_not(None) if local else col(Attempt.backend).is_(None)
    query = (
        select(Step, Run)
        .select_from(Attempt)
        .join(Step, col(Step.id) == Attempt.step_id)
        .join(Run, col(Run.id) == Step.run_id)
        .where(Attempt.state == "running", on_backend)
    )
    if project_id is not None:
        query = query.join(Task, col(Task.id) == Run.task_id).where(Task.project_id == project_id)
    running = sum(
        1
        for step, run in db.exec(query)
        if local or changing is None or step_changes_files(step, run) == changing
    )
    stopping = sum(
        is_stopping(agent)
        for agent in db.exec(select(StoppingAgent))
        if (agent.backend is not None) == local
        and (local or changing is None or agent.changes_files == changing)
        and (project_id is None or agent.project_id == project_id)
    )
    return running + stopping


def agent_is_stopping(db: Session, task_id: int) -> bool:
    """Whether the Agent of a cancelled step of the Task is still there."""
    return _any_stopping(db, StoppingAgent.task_id == task_id)


def steps_awaiting_put_back(db: Session, *where) -> list[Step]:
    """The Combine steps whose branch is yet to be put back, of the Tasks the conditions pick."""
    query = (
        select(Step)
        .join(Run, col(Run.id) == Step.run_id)
        .join(Task, col(Task.id) == Run.task_id)
        .where(col(Step.combining).is_not(None), Step.state == "cancelled", *where)
    )
    return list(db.exec(query))


def has_stopping_step(db: Session, task_id: int) -> bool:
    """Whether a cancelled step of the Task is still stopping, or its branch yet to be put back."""
    return agent_is_stopping(db, task_id) or bool(steps_awaiting_put_back(db, Task.id == task_id))


def project_has_stopping_step(db: Session, project_id: int) -> bool:
    """Whether a cancelled Agent step of the Project is still stopping, its Task there or not, or
    the branch of one yet to be put back.
    """
    return _any_stopping(db, StoppingAgent.project_id == project_id) or bool(
        steps_awaiting_put_back(db, Task.project_id == project_id)
    )


def stopping_task_ids(db: Session, project_id: int) -> set[int]:
    """The ids of the Project's Tasks with a cancelled Agent step still stopping."""
    return {
        agent.task_id
        for agent in db.exec(select(StoppingAgent).where(StoppingAgent.project_id == project_id))
        if agent.task_id is not None and is_stopping(agent)
    }


def _has_attempt_running(db: Session, task_id: int) -> bool:
    query = (
        select(Attempt.id)
        .join(Step, col(Step.id) == Attempt.step_id)
        .join(Run, col(Run.id) == Step.run_id)
        .where(Run.task_id == task_id, Attempt.state == "running")
    )
    return db.exec(query).first() is not None


def refuse_while_step_runs(db: Session, task_id: int, what: str) -> None:
    """Refuse `what` (in words, as in "open a Session") on a Task an Agent step is running on, or
    a cancelled one is still stopping on.
    """
    if _has_attempt_running(db, task_id):
        message = f"An Agent step is running on this Task, so no one can {what} until it ends."
    elif has_stopping_step(db, task_id):
        message = (
            f"A cancelled Agent step on this Task is still stopping, so no one can {what} until "
            "it has."
        )
    else:
        return
    raise RuleViolation("task_has_step_running", message, task_id=task_id)
