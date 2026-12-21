"""The Passes of a Repeat step (ADR-0063), beside the kind in `step_kinds.repeat`.

A Repeat step stays running while its body runs, as Passes. Its output is `{pass, met}`: the Pass it
is in (the number of Passes run, once it has ended) and whether `until` matched. Each Step of a Pass
is a new record that says its Pass, so the Attempts, outputs and Answers of earlier Passes stay. The
Run asks `settle` each time it is about to reach its next Step: that ends the Repeat after the Step
`until` names matched, begins the next Pass when one is done, or fails the Repeat when `max` is
spent.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import utcnow
from cdeck.workflows import files, rendering
from cdeck.workflows.models import Step
from cdeck.workflows.step_kinds.progress import Done, Failed, Progress

TYPE = "repeat"

# The reason a Repeat step fails for when `max` Passes ran without `until` matching.
SPENT = "repeat_spent"


def output_of(number: int, *, met: bool) -> dict[str, Any]:
    """What `{{ <repeat-id>.pass }}` and `{{ <repeat-id>.met }}` read."""
    return {"pass": number, "met": met}


def max_passes(step: Step) -> int | None:
    """Of a Repeat step, the most Passes it may run; None for any other Step."""
    found = (step.definition or {}).get("max")
    return found if step.type == TYPE and isinstance(found, int) else None


def _number(step: Step) -> int:
    return step.output["pass"] if step.output else 1


def in_pass(step: Step, recorded: list[Step]) -> list[Step]:
    """The records of the Repeat step's body, in the Pass it is now in."""
    assert step.definition is not None
    keys = {inner["id"] for inner in files.walk(step.definition["steps"])}
    return [r for r in recorded if r.pass_number == _number(step) and r.key in keys]


def holder_of(step: Step, recorded: list[Step]) -> Step | None:
    """The running Repeat step whose body the Step ran in; None for a Step outside every Repeat."""
    if step.pass_number is None:
        return None
    return next(
        (
            r
            for r in reversed(recorded)
            if r.type == TYPE
            and r.state == "running"
            and r.definition is not None
            and step.key in (inner["id"] for inner in files.walk(r.definition["steps"]))
        ),
        None,
    )


def reopen(step: Step, recorded: list[Step]) -> None:
    """A Retry of a Step of a Pass that a Cancel ended: the Repeat step that held it, Cancelled
    with it, runs again. A Step that Failed left its Repeat step running.
    """
    if step.pass_number is None:
        return
    for holder in reversed(recorded):
        if (
            holder.type == TYPE
            and holder.state == "cancelled"
            and holder.definition is not None
            and step.key in (inner["id"] for inner in files.walk(holder.definition["steps"]))
        ):
            holder.state, holder.finished_at = "running", None
            return


def pass_for(workflow_steps: list[dict[str, Any]], key: str, recorded: list[Step]) -> int | None:
    """The Pass a Step about to begin is in: that of the running Repeat step whose body holds it;
    None for a Step outside every Repeat.
    """
    for repeat in files.walk(workflow_steps):
        if repeat["type"] != TYPE or key not in (s["id"] for s in files.walk(repeat["steps"])):
            continue
        holder = next((r for r in reversed(recorded) if r.key == repeat["id"]), None)
        if holder is not None and holder.state == "running":
            return _number(holder)
    return None


def pending_values(workflow_steps: list[dict[str, Any]]) -> dict[str, str]:
    """Each field a Step directly in a Repeat's body gives, as empty text. A reference to one that
    has no output yet (a later Step in Pass 1, or one Skipped) then renders empty.
    """
    found: dict[str, str] = {}
    for repeat in files.walk(workflow_steps):
        if repeat["type"] != TYPE:
            continue
        for inner in repeat["steps"]:
            for name in _fields(inner):
                found[f"{inner['id']}.{name}"] = ""
    return found


def _fields(step: dict[str, Any]) -> list[str]:
    if step["type"] == "gate":
        return ["answer", "note"]
    if step["type"] in ("agent", "model"):
        properties = step.get("output", {}).get("properties", {})
        return list(properties) if isinstance(properties, dict) else []
    return []


def matched(definition: dict[str, Any], records: list[Step]) -> bool:
    """Whether the Step `until` names has succeeded among the records with one of its values."""
    until = definition["until"]
    key, field = until["value"].split(".", 1)
    wanted = {rendering.as_text(value) for value in until["in"]}
    return any(
        r.key == key
        and r.state == "succeeded"
        and isinstance(r.output, dict)
        and field in r.output
        and rendering.as_text(r.output[field]) in wanted
        for r in records
    )


def settle(db: Session, run_id: int, steps: list[Step]) -> tuple[Step, Progress] | None:
    """Carry on each running Repeat step, as the Run is about to reach its next Step: one whose
    `until` matched ends, with the Steps of the Pass not yet reached Skipped; one whose Pass is
    done begins the next; one whose Passes are spent Fails. A Repeat with a Guard (which reads
    `met`) that ends, either way, is returned as Done instead, for the core to apply, and one
    that Fails is returned as Failed. `steps` takes the Skipped records.
    """
    from cdeck.workflows.run_lookup import next_definition  # here: it imports this module

    for step in list(steps):
        if step.type != TYPE or step.state != "running" or step.definition is None:
            continue
        definition, number = step.definition, _number(step)
        records = in_pass(step, steps)
        if matched(definition, records):
            reason = (
                f"{definition['until']['value']} matched, so the Repeat ended in Pass {number}."
            )
            reached = {r.key for r in records}
            for left in files.walk(definition["steps"]):
                if left["id"] in reached:
                    continue
                steps.append(
                    Step(
                        run_id=run_id,
                        key=left["id"],
                        position=len(steps),
                        type=left["type"],
                        state="skipped",
                        pass_number=number,
                        skip_reason=reason,
                        finished_at=utcnow(),
                    )
                )
                db.add(steps[-1])
            step.output = output_of(number, met=True)
            if "guard" in definition:
                return step, Done()
            step.state, step.finished_at = "succeeded", utcnow()
        elif next_definition(definition["steps"], records) is None:  # the Pass is done
            if number < definition["max"]:
                step.output = output_of(number + 1, met=False)
            elif "guard" in definition:
                return step, Done(output_of(number, met=False))
            else:
                spent = f"{definition['until']['value']} never matched in {number} Passes."
                return step, Failed(SPENT, spent)
    return None
