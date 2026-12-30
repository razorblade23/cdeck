"""Guards (ADR-0063): a Step's condition for the Run to carry on after it, in a version 2 file.

`guard: {when: {<field>: [<values>]}, otherwise: "<message>"}` is shaped as `ask.when`. It is read
by the core once a Step has succeeded (`stopped_by`, called from `Runs.settle`), not by any one
Step kind: where it does not match, the Run ends Completed, the Steps not yet reached are
Skipped, and the message, filled in, goes out as the Run's Notification.

A Step has the fields of its own output to name. A Gate's is `answer`. A Condition has no output
of its own, so its field is `value`: what its `value:` read, which the Guard may then test before
a branch is taken.

Where a Guard stopped the Run is kept on the Step it guards, as its `guard_message`; the Step
itself succeeded. A Guard on a Repeat step reads `met`, whether `until` matched (a Repeat whose
`max` is spent with a Guard ends, instead of Failing, so that the Guard may stop the Run).
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board.models import utcnow
from cdeck.board.task_lookup import get_task
from cdeck.workflows import files, rendering, repeating
from cdeck.workflows.models import Run, Step, live
from cdeck.workflows.run_context import RunContext
from cdeck.workflows.run_lookup import step_definition, values_of


def _accepts(definition: dict[str, Any], value: Any) -> bool:
    (_, accepted), *_ = definition["guard"]["when"].items()
    return value is not None and rendering.as_text(value) in {
        rendering.as_text(a) for a in accepted
    }


def _matches(definition: dict[str, Any], step: Step, values: rendering.Values) -> bool:
    if definition["type"] == "condition":
        return _accepts(definition, values.get(definition["value"]))
    (field, _), *_ = definition["guard"]["when"].items()
    return _accepts(definition, (step.output or {}).get(field))


def stopped_answers(gate: dict[str, Any], names: list[str]) -> set[str]:
    """Those of the Gate's answer names at which its Guard stops the Run; none where it has no
    Guard.
    """
    if "guard" not in gate:
        return set()
    return {name for name in names if not _accepts(gate, name)}


def _not_reached(run: Run, step: Step, steps: list[Step], reason: str) -> list[Step]:
    """The Skipped records for the Steps of the file not reached when the Guard of `step` stopped
    the Run. A Guard in the body of a Repeat also ends the Repeat, so its Steps not yet run in the
    Pass it is in are Skipped there; earlier Passes are left as they are.
    """
    holder = repeating.holder_of(step, steps)
    in_pass: set[str] = set()
    skipped_in_pass: set[str] = set()
    if holder is not None:
        assert holder.definition is not None
        in_pass = {inner["id"] for inner in files.walk(holder.definition["steps"])}
        skipped_in_pass = {r.key for r in live(steps) if r.pass_number == step.pass_number}
        holder.state, holder.finished_at = "succeeded", utcnow()
    recorded = {s.key for s in live(steps)}
    rows: list[Step] = []
    for left in files.walk(run.workflow["steps"]):
        key = left["id"]
        if key in in_pass:
            if key in skipped_in_pass:
                continue
            pass_number = step.pass_number
        elif key in recorded:
            continue
        else:
            pass_number = None
        rows.append(Step.skipped(step.run_id, len(steps) + len(rows), left, pass_number, reason))
    return rows


def stopped_by(ctx: RunContext, db: Session, run: Run, step: Step) -> bool:
    """Whether a Guard of the Step, which has just succeeded, stopped the Run: it is then
    Completed, with the Steps not reached Skipped and the message as its Notification, or Failed
    where the message can't be filled in. False where the Step has no Guard, or it matches.
    """
    definition = step_definition(run, step)
    if "guard" not in definition:
        return False
    steps = list(db.exec(select(Step).where(Step.run_id == run.id).order_by(col(Step.position))))
    values = values_of(db, run, steps)
    if _matches(definition, step, values):
        return False
    try:
        text = rendering.render(definition["guard"]["otherwise"], values)
    except rendering.RenderError as error:
        ctx.fail(run, step, "prompt_not_rendered", str(error))
        return True
    step.guard_message = text
    reason = f"The Guard of {step.key!r} stopped the Run."
    for skipped in _not_reached(run, step, steps, reason):
        db.add(skipped)
    db.flush()
    ctx.notify("notify", run, text)
    ctx.begin_next(db, run, get_task(db, run.task_id))
    return True
