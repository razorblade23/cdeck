"""A plain sentence for each Step of a Workflow's text, for the editor's cards (ADR-0060).

Made from a Step's own fields, and from the kind alone where they are missing or of the wrong
kind: a half-written Step never fails here. Nothing in this module judges a file; `files` does.
"""

from collections.abc import Callable
from typing import Any

from cdeck.workflows.step_children import child_lists

_SHORT = 60


def sentences(document: Any) -> dict[str, str]:
    """A sentence for every Step of the document, those inside a Condition too, by Step id.

    Anything that is not a Step with an id and a known type is left out.
    """
    found: dict[str, str] = {}
    steps = document.get("steps") if isinstance(document, dict) else None
    _collect(steps, found)
    return found


def _collect(steps: Any, found: dict[str, str]) -> None:
    if not isinstance(steps, list):
        return
    for step in steps:
        if not isinstance(step, dict):
            continue
        step_id, kind = step.get("id"), step.get("type")
        if isinstance(step_id, str) and step_id and isinstance(kind, str) and kind in _KINDS:
            found[step_id] = _KINDS[kind](step)
        for _, branch in child_lists(step):
            _collect(branch, found)


def _text(step: dict, key: str) -> str | None:
    value = step.get(key)
    if not isinstance(value, str) or not value.strip():
        return None
    line = " ".join(value.split())
    return line if len(line) <= _SHORT else line[: _SHORT - 1].rstrip() + "…"


def _names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def _agent(step: dict) -> str:
    who = "Codex" if step.get("agent") == "codex" else "An Agent"
    skill = _text(step, "skill")
    what = (
        f"{who} works on the Task with the {skill} skill" if skill else f"{who} works on the Task"
    )
    if step.get("changes_files") is False:
        return f"{what} without changing files.{_noting(step)}"
    return f"{what} in its Worktree.{_noting(step)}"


def _model(step: dict) -> str:
    backend = _text(step, "backend")
    where = f" on the {backend} Backend" if backend else ""
    return f"Asks a model one question{where} and reads a structured answer.{_noting(step)}"


def _noting(step: dict) -> str:
    """What a Step's `assess.note` and `assess.suggest` add to its sentence (ADR-0089)."""
    assess = step.get("assess")
    field = _text(assess, "note") if isinstance(assess, dict) else None
    noted = "" if field is None else f" Leaves what it found, its `{field}`, as a Note on the Task."
    suggest = assess.get("suggest") if isinstance(assess, dict) else None
    value = _text(suggest, "value") if isinstance(suggest, dict) else None
    if value is None:
        return noted
    return (
        f"{noted} Where its `{value}` says that the Task should not be done, or is blocked by "
        "another, the Run waits at a Gate for you."
    )


def _condition(step: dict) -> str:
    value = _text(step, "value")
    cases = step.get("cases")
    names = [str(name) for name in cases] if isinstance(cases, dict) else []
    if value is None:
        return "Chooses which Steps run next from the value of an earlier Step."
    if not names:
        return f"Chooses which Steps run next from {value}."
    return f"Chooses which Steps run next from {value}: {', '.join(names)} or otherwise."


def _issue(step: dict) -> str:
    comment = _text(step, "comment")
    if comment is None:
        return "Comments on the Issue of the Task."
    return f"Comments on the Issue of the Task: {comment}"


def _task(step: dict) -> str:
    create = step.get("create")
    if isinstance(create, dict):
        source = _text(create, "from")
        return (
            f"Creates a Child Task for each item of {source}."
            if source
            else "Creates Child Tasks from an earlier list."
        )
    parts = []
    if added := _names(step.get("add")):
        parts.append(f"adds the Labels {', '.join(added)}")
    if removed := _names(step.get("remove")):
        parts.append(f"removes the Labels {', '.join(removed)}")
    if _text(step, "note"):
        parts.append("adds a Note")
    if not parts:
        return "Records a result on the Task: Labels or a Note."
    return f"Records on the Task: it {' and '.join(parts)}."


def _notify(step: dict) -> str:
    message = _text(step, "message")
    return f"Notifies you: {message}" if message else "Notifies you."


def _gate(step: dict) -> str:
    message = _text(step, "message")
    answers = step.get("answers")
    names = []
    for answer in answers if isinstance(answers, list) else ():
        name = answer.get("answer") if isinstance(answer, dict) else answer
        if isinstance(name, str) and name:
            names.append(name)
    what = f"Stops for your Answer: {message}" if message else "Stops for your Answer."
    return f"{what} ({'/'.join(names)})" if names else what


def _delegate(step: dict) -> str:
    workflow, tasks = _text(step, "workflow"), _text(step, "tasks")
    if workflow and tasks:
        return f"Begins a Child Run of {workflow} for each Child Task that {tasks} made."
    return "Begins a Child Run for each Child Task an earlier Step made."


def _join(step: dict) -> str:
    delegate = _text(step, "delegate")
    of = f"those of {delegate}" if delegate else "those of a Delegate step"
    return f"Waits until the Child Runs, {of}, are Completed or Cancelled."


def _combine(step: dict) -> str:
    join = _text(step, "join")
    after = f" after {join}" if join else ""
    return f"Merges the branches of the Completed Child Runs onto the Task's branch{after}."


def _merge(step: dict) -> str:
    merges = "Merges the Task's branch through its Pull request"
    if not isinstance(step.get("resolve"), dict):
        return f"{merges}."
    return f"{merges}, and an Agent may resolve a Conflict with the default branch first."


def repeat_phrase(step: dict) -> str:
    """When a Repeat step stops, as "until <value>, at most <max> times", leaving out what the
    step does not say. Of a Repeat's sentence and of its line in an outline.
    """
    until = step.get("until")
    listed = until if isinstance(until, list) else [until]
    values = [_text(one, "value") for one in listed if isinstance(one, dict)]
    value = " and ".join(v for v in values if v)
    most = step.get("max")
    parts = [f"until {value}"] if value else []
    if isinstance(most, int) and not isinstance(most, bool):
        parts.append(f"at most {most} times")
    return ", ".join(parts)


def _repeat(step: dict) -> str:
    phrase = repeat_phrase(step)
    return f"Runs its Steps again {phrase}." if phrase else "Runs its Steps again."


_KINDS: dict[str, Callable[[dict], str]] = {
    "agent": _agent,
    "model": _model,
    "condition": _condition,
    "issue": _issue,
    "task": _task,
    "notify": _notify,
    "gate": _gate,
    "delegate": _delegate,
    "join": _join,
    "combine": _combine,
    "merge": _merge,
    "repeat": _repeat,
}
