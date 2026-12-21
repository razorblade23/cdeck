"""Guards (ADR-0063): a Step's condition for the Run to carry on after it, in a version 2 file.

`guard: {when: {<field>: [<values>]}, otherwise: "<message>"}` is shaped as `ask.when`. It is read
by the core once a Step has succeeded (`stopped_by`, called from `Runs.settle`), not by any one
Step kind: where it does not match, the Run ends Completed, the Steps not yet reached are
Skipped, and the message, filled in, goes out as the Run's Notification.

A Step has the fields of its own output to name. A Gate's is `answer`. A Condition has no output
of its own, so its field is `value`: what its `value:` read, which the Guard may then test before
a branch is taken.

Where a Guard stopped the Run is kept on the Step it guards, as its `failure_reason` "guard" and
`failure_message` the message, which the Run page reads as `guard_message` (`read_fields`); the
Step itself succeeded.
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import utcnow
from cdeck.board.task_lookup import get_task
from cdeck.workflows import files, rendering
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_context import RunContext
from cdeck.workflows.run_lookup import step_definition, values_of

# Of the Step a Guard stopped the Run at, its `failure_reason`.
GUARD_STOP = "guard"


def _matches(definition: dict[str, Any], step: Step, values: rendering.Values) -> bool:
    (field, accepted), *_ = definition["guard"]["when"].items()
    if definition["type"] == "condition":
        value = values.get(definition["value"])
    else:
        value = (step.output or {}).get(field)
    return value is not None and rendering.as_text(value) in accepted


def stopped_by(ctx: RunContext, db: Session, run: Run, step: Step) -> bool:
    """Whether a Guard of the Step, which has just succeeded, stopped the Run: it is then
    Completed, with the Steps not reached Skipped and the message as its Notification, or Failed
    where the message can't be filled in. False where the Step has no Guard, or it matches.
    """
    definition = step_definition(run, step)
    if "guard" not in definition:
        return False
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    values = values_of(run, steps)
    if _matches(definition, step, values):
        return False
    try:
        text = rendering.render(definition["guard"]["otherwise"], values)
    except rendering.RenderError as error:
        ctx.fail(run, step, "prompt_not_rendered", str(error))
        return True
    step.failure_reason, step.failure_message = GUARD_STOP, text
    reason = f"The Guard of {step.key!r} stopped the Run."
    recorded = {s.key for s in steps}
    for skipped in files.walk(run.workflow["steps"]):
        if skipped["id"] in recorded:
            continue
        db.add(
            Step(
                run_id=step.run_id,
                key=skipped["id"],
                position=len(recorded),
                type=skipped["type"],
                state="skipped",
                skip_reason=reason,
                finished_at=utcnow(),
            )
        )
        recorded.add(skipped["id"])
    db.flush()
    ctx.notify("notify", run, text)
    ctx.begin_next(db, run, get_task(db, run.task_id))
    return True


def read_fields(step: Step) -> dict[str, Any]:
    """What the Run page reads of a Step a Guard stopped the Run at: its message as
    `guard_message`, and no failure; `{}` for any other Step.
    """
    if step.failure_reason != GUARD_STOP:
        return {}
    return {"guard_message": step.failure_message, "failure_reason": None, "failure_message": None}
