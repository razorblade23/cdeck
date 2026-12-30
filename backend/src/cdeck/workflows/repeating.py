"""The Passes of a Repeat step (ADR-0063), beside the kind in `step_kinds.repeat`.

A Repeat step stays running while its body runs, as Passes. Its output is `{pass, met}`: the Pass it
is in (the number of Passes run, once it has ended) and whether `until` matched. `until` is one
`{value, in}` or a list of them, all of which must match (ADR-0080). Each Step of a Pass
is a new record that says its Pass, so the Attempts, outputs and Answers of earlier Passes stay. The
Run asks `settle` each time it is about to reach its next Step: that checks `until` once the last
Step it names has succeeded or was Skipped, ends the Repeat on a match (or, with
`last_pass: check_only`, in the last Pass without one), begins the next Pass when one is done, or
fails the Repeat when `max` is spent.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board.models import utcnow
from cdeck.workflows import files, step_values
from cdeck.workflows.models import Step, live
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
    return [r for r in live(recorded) if r.pass_number == _number(step) and r.key in keys]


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
    """Each field a Step directly in a Repeat's body gives, and each a Step with `when` gives, as
    empty text. A reference to one that has no output yet (a later Step in Pass 1, or one
    Skipped) then renders empty.
    """
    in_bodies = {
        inner["id"]
        for repeat in files.walk(workflow_steps)
        if repeat["type"] == TYPE
        for inner in repeat["steps"]
    }
    return {
        f"{step['id']}.{name}": ""
        for step in files.walk(workflow_steps)
        if step["id"] in in_bodies or "when" in step
        for name in _fields(step)
    }


def _fields(step: dict[str, Any]) -> list[str]:
    if step["type"] == "gate":
        return ["answer", "note"]
    if step["type"] in ("agent", "model"):
        properties = step.get("output", {}).get("properties", {})
        return list(properties) if isinstance(properties, dict) else []
    return []


def conditions(definition: dict[str, Any]) -> list[dict[str, Any]]:
    """What `until` asks, each as `{value, in}`, whether the file writes one or a list."""
    until = definition["until"]
    return until if isinstance(until, list) else [until]


def last_named(definition: dict[str, Any]) -> str:
    """The id of the Step, of those `until` names, that comes last in the body: `until` is checked
    once it has run.
    """
    named = {condition["value"].split(".", 1)[0] for condition in conditions(definition)}
    return [inner["id"] for inner in definition["steps"] if inner["id"] in named][-1]


def _checked(definition: dict[str, Any], records: list[Step]) -> bool:
    """Whether the Pass of these records has reached the check of `until`."""
    last = last_named(definition)
    return any(r.key == last and r.state in ("succeeded", "skipped") for r in records)


def _holds(condition: dict[str, Any], steps: list[Step]) -> bool:
    """A Step that has no output yet counts as matching, so that only what a Step did say keeps
    the loop open. An output that lacks the field says something else than the values listed.
    """
    found = step_values.matches(condition, steps)
    if found is None:
        return not step_values.has_output(condition["value"], steps)
    return found


def matched(definition: dict[str, Any], steps: list[Step]) -> bool:
    """Whether all of `until` matches, on each Step's latest output among all of the Run's."""
    return all(_holds(condition, steps) for condition in conditions(definition))


def _references(definition: dict[str, Any]) -> str:
    return " and ".join(condition["value"] for condition in conditions(definition))


def _skip_rest(
    db: Session,
    run_id: int,
    steps: list[Step],
    step: Step,
    records: list[Step],
    reason: str,
) -> None:
    """Record as Skipped each Step of the Repeat step's Pass that was not reached."""
    assert step.definition is not None
    reached = {r.key for r in records}
    for left in files.walk(step.definition["steps"]):
        if left["id"] in reached:
            continue
        steps.append(Step.skipped(run_id, len(steps), left, _number(step), reason))
        db.add(steps[-1])


def settle(db: Session, run_id: int, steps: list[Step]) -> tuple[Step, Progress] | None:
    """Carry on each running Repeat step, as the Run is about to reach its next Step: one whose
    `until` matched ends, with the Steps of the Pass not yet reached Skipped, as does one with
    `last_pass: check_only` whose `until` didn't match in the last Pass; one whose Pass is done
    begins the next; one whose Passes are spent Fails. A Repeat with a Guard (which reads `met`)
    that ends, either way, is returned as Done instead, for the core to apply, and one that Fails
    is returned as Failed. `steps` takes the Skipped records.
    """
    from cdeck.workflows.run_lookup import next_definition  # here: it imports this module

    for step in list(steps):
        if step.type != TYPE or step.state != "running" or step.definition is None:
            continue
        definition, number = step.definition, _number(step)
        records = in_pass(step, steps)
        checked = _checked(definition, records)
        met = checked and matched(definition, steps)
        ends_unmet = (
            checked and number >= definition["max"] and definition.get("last_pass") == "check_only"
        )
        if met or ends_unmet:
            what = _references(definition)
            reason = (
                f"{what} matched, so the Repeat ended in Pass {number}."
                if met
                else f"{what} didn't match in the last Pass, so the Repeat ended at its check."
            )
            _skip_rest(db, run_id, steps, step, records, reason)
            step.output = output_of(number, met=met)
            if "guard" in definition:
                return step, Done()
            step.state, step.finished_at = "succeeded", utcnow()
        elif next_definition(definition["steps"], records) is None:  # the Pass is done
            if number < definition["max"]:
                step.output = output_of(number + 1, met=False)
            elif "guard" in definition:
                return step, Done(output_of(number, met=False))
            else:
                spent = f"{_references(definition)} never matched in {number} Passes."
                return step, Failed(SPENT, spent)
    return None
