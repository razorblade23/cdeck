"""A step's list of findings (ADR-0070, ADR-0075). `findings: <field>` on an Agent or Model step
names an array field of its `output`. Here are its shape, which cdeck fills in, the rules a list
must keep, how it reads as text, and `of_run`, which gives each step's latest list of a Run.

The model keeps the list and returns it whole; cdeck stores no finding of its own. Whatever reads
the findings of a Run goes through `of_run`, so that what cdeck lays on top of a step's list (an
Answer of yours that overrules a finding, a fixer that settles a tidy-up, see `settling`) is laid
there once.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, select

from cdeck.workflows import overruling, settling
from cdeck.workflows.models import Attempt, Run, Step

_TEXT = {"type": "string"}


def _text(description: str) -> dict[str, str]:
    return {"type": "string", "description": description}


def _one_of(*values: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(values)}


# Every field of a finding, in the order it is told. Each is required and no other allowed, which
# Codex insists on.
PROPERTIES: dict[str, dict[str, Any]] = {
    "number": {"type": "integer", "minimum": 1, "description": "The same in every Pass."},
    "title": _TEXT,
    "grade": _one_of("blocking", "tidy_up", "other"),
    "basis": _one_of("wrong_behaviour", "spec", "test", "unasked", "rule", "secret", "none"),
    "where": _text("File and line."),
    "problem": _text("What is wrong, and what should be instead."),
    "trigger": _text("For wrong behaviour."),
    "path": _text("For wrong behaviour."),
    "outcome": _text("For wrong behaviour."),
    "older": {"type": "boolean", "description": "Whether it is older than the change."},
    "state": _one_of("open", "fixed", "rejected", "deferred"),
    "reason": _TEXT,
    "covered_by": _text("The open Task that covers it, such as T-12, or empty."),
}


def fields_in(workflow: dict[str, Any]) -> dict[str, str]:
    """The output field of each step of a Workflow that has a list of findings, by step id."""
    from cdeck.workflows import files  # here: it imports this module

    return {
        step["id"]: step["findings"]
        for step in files.walk(workflow.get("steps", []))
        if "findings" in step
    }


def file_problem(step: dict[str, Any]) -> tuple[str, tuple[Any, ...]] | None:
    """What is wrong with the Step's `findings` key, and where in the Step, or None."""
    name = step["findings"]
    field = step.get("output", {}).get("properties", {}).get(name)
    start = f"Step {step['id']!r}: `findings` names {name!r}"
    if not isinstance(field, dict) or field.get("type") != "array":
        return f"{start}, which must be an array field (`type: array`) of its `output`.", (
            "findings",
        )
    if "items" in field:
        return f"{start}, whose `items` cdeck fills in: take `items` out.", (
            "output",
            "properties",
            name,
            "items",
        )
    return None


def filled(schema: dict[str, Any] | None, field: str | None) -> dict[str, Any] | None:
    """The step's `output` schema as an Attempt is given it: the field `findings` names holds
    findings, and is required.
    """
    if schema is None or field is None:
        return schema
    items = {
        "type": "object",
        "additionalProperties": False,
        "required": list(PROPERTIES),
        "properties": PROPERTIES,
    }
    properties = dict(schema["properties"])
    properties[field] = {**properties[field], "items": items}
    required = schema.get("required", [])
    if field not in required:
        required = [*required, field]
    return {**schema, "required": required, "properties": properties}


def output_problem(
    db: Session, run: Run, step: Step, definition: dict[str, Any], output: Any
) -> str | None:
    """The rules an output's list of findings breaks, all of them in words, or None. `output` fits
    the schema `filled` gave.
    """
    if "findings" not in definition:
        return None
    may_defer = _answered(db, run, step)
    # A blocking finding you deferred at a Gate may be copied into a later list as it is.
    yours = _overruled(db, run)
    clean = output.get("verdict") == "clean"
    problems: list[str] = []
    seen: set[int] = set()
    for finding in output[definition["findings"]]:
        number = int(finding["number"])
        name = f"Finding #{number}"
        grade, state = finding["grade"], finding["state"]
        if number in seen:
            problems.append(f"{name}: its number is used twice.")
        seen.add(number)
        if grade == "blocking" and finding["basis"] == "none":
            problems.append(f"{name} is blocking, and its basis is `none`.")
        if finding["basis"] == "wrong_behaviour" or (state == "deferred" and grade == "other"):
            lacking = [
                word
                for key, word in (
                    ("trigger", "a trigger"),
                    ("path", "a path"),
                    ("outcome", "an outcome"),
                )
                if not finding[key].strip()
            ]
            if lacking:
                *first, last = lacking
                words = f"{', '.join(first)} and {last}" if first else last
                problems.append(f"{name} lacks {words}.")
        if state in ("rejected", "deferred") and not finding["reason"].strip():
            problems.append(f"{name} is {state} without a reason.")
        if grade == "other" and state == "open":
            problems.append(f"{name} is of the grade `other` and open: reject or defer it.")
        deferred_by_you = yours.get((step.key, number)) == "deferred"
        if grade == "blocking" and state == "deferred" and not (may_defer or deferred_by_you):
            problems.append(
                f"{name} is blocking and deferred, and you answered no question of this step."
            )
        if clean and grade == "blocking" and state == "open":
            problems.append(f"The verdict is `clean`, and finding #{number} is blocking and open.")
    return " ".join(problems) or None


def _answered(db: Session, run: Run, step: Step) -> bool:
    """Whether you answered a question of the step in this Run, in any Pass."""
    query = (
        select(Attempt.id)
        .join(Step, col(Step.id) == col(Attempt.step_id))
        .where(Step.run_id == run.id, Step.key == step.key, col(Attempt.answer).is_not(None))
    )
    return db.exec(query).first() is not None


def _overruled(db: Session, run: Run) -> dict[tuple[str, int], str]:
    """What you did to findings at the Gates of the Run, by step and number, the last one last."""
    gates = overruling.gates_in(run.workflow)
    if not gates:
        return {}
    query = (
        select(Step)
        .where(Step.run_id == run.id, col(Step.key).in_(gates), Step.state == "succeeded")
        .order_by(col(Step.position), col(Step.id))
    )
    return {
        k: v for gate in db.exec(query) for k, v in overruling.overruled_by(gate.output).items()
    }


def listed_at(db: Session, run: Run, gate: dict[str, Any]) -> dict[tuple[str, int], dict]:
    """The open blocking findings that the Gate with this definition lists while the Run waits at
    it, by step and number; none for a Gate none of whose answers has `findings`.
    """
    if not overruling.of_answers(gate):
        return {}
    return {
        (one.key, int(finding["number"])): finding
        for one in of_run(db, run)
        for finding in one.findings
        if finding["grade"] == "blocking" and finding["state"] == "open"
    }


class FindingsList(list):
    """A list of findings among the values a Step's text may name, which reads as `text`."""


def text(found: list[dict[str, Any]]) -> str:
    """The list as it is read in a prompt, a Note, a message and `{{ history }}`: a paragraph for
    each finding, its empty fields left out.
    """
    return "\n\n".join(_paragraph(finding) for finding in found)


_LABELS = {
    "basis": "Basis",
    "where": "Where",
    "problem": "Problem",
    "trigger": "Trigger",
    "path": "Path",
    "outcome": "Outcome",
    "older": "Older than the change",
    "reason": "Reason",
    "covered_by": "Covered by",
}


def _paragraph(finding: dict[str, Any]) -> str:
    head = f"#{int(finding['number'])} {finding['grade']}, {finding['state']}"
    title = " ".join(finding["title"].split())
    lines = [f"{head}: {title}" if title else head]
    for key, label in _LABELS.items():
        value = finding[key]
        if key == "older":
            if value:
                lines.append(label)
        elif (key, value) != ("basis", "none") and value.strip():
            # A blank line would split the paragraph.
            said = "\n".join(line for line in value.strip().splitlines() if line.strip())
            lines.append(f"{label}: {said}")
    return "\n".join(lines)


@dataclass(frozen=True)
class StepFindings:
    """The latest list of one step of a Run: that of its latest Pass that gave one."""

    key: str  # the step's id in the file
    field: str  # the output field that holds the list
    step_id: int  # the record that gave it
    pass_number: int | None
    findings: list[dict[str, Any]]  # copies: changing them stores nothing
    # The numbers of the open tidy-ups that a fixer was to settle and left.
    not_fixed: frozenset[int] = frozenset()
    # The numbers of the blocking findings whose state is what you made it at a Gate.
    overruled: frozenset[int] = frozenset()


def of_run(db: Session, run: Run) -> list[StepFindings]:
    """The findings of each step of the Run, from its latest list, in the order the steps were
    first reached. The lists of two steps are never merged. A step that has given no list is not
    among them. On a list lies what a later step that `settles` it said of its tidy-ups, and on
    top of that your overruling at a Gate. That counts for the list you were shown: a step that
    gives a list afterwards, as in a later Pass or after a Retry, has it stand as it is.
    """
    fields = fields_in(run.workflow)
    if not fields:
        return []
    settlers = settling.settlers_in(run.workflow)
    gates = overruling.gates_in(run.workflow)
    query = (
        select(Step)
        .where(Step.run_id == run.id, col(Step.key).in_({*fields, *settlers, *gates}))
        .order_by(col(Step.position), col(Step.id))
    )
    latest: dict[str, StepFindings] = {}
    # When the record that gave each list held was finished.
    given: dict[str, datetime | None] = {}
    # In the order the Steps were recorded, so a newer list replaces what was settled on the one
    # before it.
    for step in db.exec(query):
        output = step.output if isinstance(step.output, dict) else {}
        if step.key in settlers and step.state == "succeeded":
            target, field = settlers[step.key]
            if target in latest and isinstance(answers := output.get(field), list):
                latest[target] = _settle(latest[target], answers)
        if step.key in gates and step.state == "succeeded":
            assert step.finished_at is not None
            for key, one in latest.items():
                # A record before the Gate that has run again since holds a list you never saw.
                if (when := given[key]) is not None and when <= step.finished_at:
                    findings = overruling.laid_on(key, one.findings, step.output or {})
                    latest[key] = replace(one, findings=findings)
        if step.key in fields and isinstance(found := output.get(fields[step.key]), list):
            assert step.id is not None
            latest[step.key] = StepFindings(
                step.key, fields[step.key], step.id, step.pass_number, [dict(f) for f in found]
            )
            given[step.key] = step.finished_at
    yours = _overruled(db, run)
    return [_marked(one, yours) for one in latest.values()]


def _marked(one: StepFindings, yours: dict[tuple[str, int], str]) -> StepFindings:
    """The list with the numbers of what stands as you made it, also where a later list only
    repeats it.
    """
    numbers = frozenset(
        int(f["number"])
        for f in one.findings
        if f["grade"] == "blocking" and yours.get((one.key, int(f["number"]))) == f["state"]
    )
    return replace(one, overruled=numbers)


@dataclass(frozen=True)
class Blocking:
    """The blocking findings of one step's latest list."""

    step_id: int  # the record that gave the list
    open: list[dict[str, Any]]
    overruled: list[dict[str, Any]]  # those you rejected or deferred at a Gate


def blocking_of(db: Session, run: Run, key: str) -> Blocking | None:
    """Which blocking findings of the step `key` are still open, and which did you overrule. None
    where the step has given no list.
    """
    one = next((one for one in of_run(db, run) if one.key == key), None)
    if one is None:
        return None
    blocking = [f for f in one.findings if f["grade"] == "blocking"]
    return Blocking(
        one.step_id,
        [f for f in blocking if f["state"] == "open"],
        [f for f in blocking if int(f["number"]) in one.overruled],
    )


def _settle(one: StepFindings, answers: list[dict[str, Any]]) -> StepFindings:
    settled = settling.settled(one.findings, answers)
    return replace(
        one,
        findings=settled,
        not_fixed=frozenset(
            int(f["number"]) for f in settled if f["grade"] == "tidy_up" and f["state"] == "open"
        ),
    )
