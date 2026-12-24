"""The Task Step kind (ADR-0036, ADR-0056): recording a Note, a Track change or new Tasks on the
Task of the Run.
"""

from sqlmodel import Session, select

from cdeck.board.errors import InvalidInput
from cdeck.board.models import Task
from cdeck.board.task_lookup import get_task
from cdeck.workflows import rendering, task_creating, task_steps
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_context import AgentSteps
from cdeck.workflows.run_lookup import definition_of, values_of
from cdeck.workflows.step_kinds.kind import LookedAtKind
from cdeck.workflows.step_kinds.progress import Done, Failed


def carry_out(ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
    """Record what the Task step says on the Task, then carry the Run on or fail it. The
    writes and the step's success are saved together, so a step caught by a restart is carried
    out again whole, and its Note is not added twice.
    """
    definition = definition_of(run, step.key)
    look = ctx.begin_look(step)
    steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
    failure: tuple[str, str | None] | None = None
    note = None
    items: list[task_creating.Item] = []
    try:
        if "note" in definition:
            note = rendering.render(definition["note"], ctx.values(db, run, steps))
        if "create" in definition:
            items = task_creating.plan(definition["create"], values_of(db, run, steps))
    except rendering.RenderError as error:
        failure = ("prompt_not_rendered", str(error))
    except task_creating.BadItems as error:
        failure = (error.reason, str(error))
    if not ctx.relock(db, run, step, look):
        return False
    assert run.id is not None
    if failure is None and db.get(Task, run.task_id) is None:
        failure = ("task_gone", None)
    if failure is None:
        try:
            if "create" in definition:
                step.output = {
                    "items": task_creating.write(
                        db,
                        run.id,
                        get_task(db, run.task_id),
                        step.key,
                        definition["create"],
                        items,
                    )
                }
            else:
                task_steps.write(db, run.id, run.task_id, step.key, definition, note)
        except task_creating.BadItems as error:
            failure = (error.reason, str(error))
        except InvalidInput as error:
            failure = (error.reason, error.message)
    ctx.settle(db, run, step, Failed(*failure) if failure is not None else Done())
    ctx.commit(db)
    return True


class TaskKind(LookedAtKind):
    type = "task"
    group = "Record"

    def look(self, ctx: AgentSteps, db: Session, run: Run, step: Step) -> bool:
        return carry_out(ctx, db, run, step)


TASK = TaskKind()
