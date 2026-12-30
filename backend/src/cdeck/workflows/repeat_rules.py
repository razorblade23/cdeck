"""What version 2 of the Workflow file format says of a Repeat step (ADR-0063), beyond the schema:
what its body may hold, what its `until` may name and what the references in and after it read.
"""

from typing import Any

from cdeck.workflows import files, repeating

# The kinds of Step a Repeat's body may hold, so that a Pass writes nothing outside the Task's
# branch and the Repeat stays bounded.
BODY_KINDS = ("agent", "model", "condition", "gate", "notify")

# The fields a Repeat step gives, which a reference may read.
OWN_FIELDS: dict[str, Any] = {"pass": {}, "met": {"enum": [True, False]}}

_Place = tuple[Any, ...]


def problem(document: dict) -> tuple[str, _Place] | None:
    """The first thing wrong with a Repeat step of the file, with its place in the document."""
    for path, step in files._placed(document["steps"], ("steps",)):
        if step["type"] == "repeat" and (found := _repeat_problem(step, path)) is not None:
            return found
    return None


def _repeat_problem(step: dict, path: _Place) -> tuple[str, _Place] | None:
    for inner_path, inner in files._placed(step["steps"], (*path, "steps")):
        if inner["type"] == "repeat":
            return (
                f"Step {inner['id']!r} is a Repeat step inside the Repeat step {step['id']!r}, "
                "which may not hold another.",
                (*inner_path, "type"),
            )
        if inner["type"] not in BODY_KINDS:
            return (
                f"Step {inner['id']!r} is a {inner['type']} step, which the Repeat step "
                f"{step['id']!r} may not hold: only Agent, Model, Condition, Gate and Notify "
                "steps.",
                (*inner_path, "type"),
            )
    return _until_problem(step, path)


def _until_problem(step: dict, path: _Place) -> tuple[str, _Place] | None:
    listed = isinstance(step["until"], list)
    for number, condition in enumerate(repeating.conditions(step)):
        at = (*path, "until", number) if listed else (*path, "until")
        if found := _condition_problem(step, condition, at):
            return found
    return None


def _condition_problem(step: dict, until: dict, at: _Place) -> tuple[str, _Place] | None:
    """What is wrong with one `{value, in}` of a Repeat step's `until`."""
    key, field = until["value"].split(".", 1)
    direct = {inner["id"]: inner for inner in step["steps"]}
    if key not in direct:
        nested = any(inner["id"] == key for _, inner in files._placed(step["steps"], ()))
        where = "inside one of its Conditions" if nested else "which is not one of its Steps"
        return (
            f"Repeat {step['id']!r}: `until` reads {until['value']!r}, {where}. It must name a "
            "Step directly in its `steps`.",
            (*at, "value"),
        )
    fields = given(direct[key])
    schema_of_field = None if fields is None else fields.get(field)
    if schema_of_field is None or not isinstance(schema_of_field.get("enum"), list):
        return (
            f"Repeat {step['id']!r}: `until` reads {until['value']!r}, which must be a field of "
            "the Step's output with an `enum`.",
            (*at, "value"),
        )
    values = {files._enum_text(v) for v in schema_of_field["enum"]}
    for index, value in enumerate(until["in"]):
        if files._enum_text(value) not in values:
            return (
                f"Repeat {step['id']!r}: `until` gives {files._enum_text(value)!r}, which is not "
                f"a value of the `enum` of {until['value']!r}.",
                (*at, "in", index),
            )
    return None


def given(step: dict) -> dict[str, Any] | None:
    """The fields a Step gives that a Repeat's `until` or a reference may read, each as its schema
    (and whether it is required); None for a Step that gives none.
    """
    if "pull_request" in step:  # it may fail and let the Run go on, so it gives nothing certain
        return None
    if step["type"] in ("agent", "model"):
        return files._output_fields(step)
    if step["type"] == "gate":
        return {"answer": {"enum": files.answer_names(step)}, "note": {}}
    return None


def reference_problem(
    step: dict, path: _Place, known: dict[str, dict[str, Any]], agents: frozenset[str]
) -> files._Problem | None:
    """What is wrong with how the Steps of the body name values, and, in `known`, what a Step
    after the Repeat may name: its own `pass` and `met`, and the fields of the body's Steps up
    to the last one `until` names, which have run in every Pass.

    In the body, a Step may name any Step directly in it, one that follows too: in Pass 1 it has
    no output yet and reads empty, and in Pass 2 it reads Pass 1.
    """
    inside = {**known, step["id"]: OWN_FIELDS}
    for inner in step["steps"]:
        if (fields := given(inner)) is not None:
            inside[inner["id"]] = fields
    if found := files._reference_problem(step["steps"], (*path, "steps"), inside, agents):
        return found
    known[step["id"]] = OWN_FIELDS
    until_step = repeating.last_named(step)
    for inner in step["steps"]:
        if (fields := given(inner)) is not None:
            known[inner["id"]] = fields
        if inner["id"] == until_step:
            break
    # A Step with `when` is certain in no Pass: whoever names it reads what it has, or nothing.
    for inner in step["steps"]:
        if "when" in inner and (fields := given(inner)) is not None:
            known[inner["id"]] = fields
    return None
