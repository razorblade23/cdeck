"""What an Issue step used to do besides comment, and now a Task step does (ADR-0036).

An Issue step takes `comment` only. A file written before that, whose Issue steps still have
`add`, `remove` or `create`, is refused with what to write instead, and so is a Run that began
with such a file and reaches that step. Both use the explanation here, which shows the Task step
that replaces the keys, so that nobody has to look anything up.
"""

from typing import Any

import yaml

# The keys that moved to a Task step, in the order the replacement shows them.
MOVED = ("add", "remove", "create")

_WHY = (
    "An Issue step only comments on the Issue now: Labels and Child Tasks are cdeck's own, and a "
    "Task step adds, removes and creates them in cdeck, writing nothing to GitHub."
)
_CREATE = (
    "`create` makes Child Tasks of the Run's Task in place of Sub-issues. Each item of the list "
    "may name `blocked_by` as one earlier item or a list of them, as before."
)


def moved_keys(step: dict[str, Any]) -> list[str]:
    """The keys of an Issue step that it no longer takes, in the order a Task step shows them."""
    return [key for key in MOVED if key in step]


def is_stale(step: Any) -> bool:
    """Whether this is an Issue step with a key that moved. Tolerant of a step that is not well
    formed, which the schema reports.
    """
    return isinstance(step, dict) and step.get("type") == "issue" and bool(moved_keys(step))


def explanation(step: Any) -> str | None:
    """Why this Issue step can't be used, and the steps that replace it; None where it is fine,
    or is no Issue step.
    """
    return _explain([step]) if is_stale(step) else None


def _explain(stale: list[dict[str, Any]]) -> str:
    """The reason and the replacement of each of these Issue steps, the reason said once."""
    parts = [_WHY]
    if any("create" in step for step in stale):
        parts.append(_CREATE)
    parts.extend(_replacement(step) for step in stale)
    return "\n".join(parts)


def _replacement(step: dict[str, Any]) -> str:
    moved = moved_keys(step)
    name = ", ".join(f"`{key}`" for key in moved)
    task: dict[str, Any] = {"id": step.get("id"), "type": "task"}
    task.update({key: step[key] for key in moved})
    text = f"Step {step.get('id')!r} is an Issue step with {name}. Replace it with:\n" + _indented(
        _as_yaml([task])
    )
    if "comment" in step:
        # The comment keeps an Issue step of its own, in a new id, after the Task step.
        again = {"id": f"{step.get('id')}-comment", "type": "issue", "comment": step["comment"]}
        text += "\nand, as it also comments, keep the comment as a second step after it:\n"
        text += _indented(_as_yaml([again]))
    return text


class _Dumper(yaml.SafeDumper):
    """Writes a list of plain values on one line, as a Workflow file usually does: `[a, b]`."""

    def represent_sequence(self, tag: str, sequence: Any, flow_style: bool | None = None) -> Any:
        simple = all(not isinstance(item, dict | list) for item in sequence)
        return super().represent_sequence(tag, sequence, flow_style=True if simple else None)


def _as_yaml(items: list[dict[str, Any]]) -> str:
    return yaml.dump(items, Dumper=_Dumper, sort_keys=False, default_flow_style=False).rstrip()


def _indented(text: str) -> str:
    return "\n".join(f"  {line}" for line in text.splitlines())


def first_in(steps: Any) -> tuple[str, tuple[Any, ...]] | None:
    """The explanation for every Issue step of this list of Steps, and of the branches of the
    Conditions among them, that has a key that moved, with the place in the file of the key of the
    first; None if there is none. `steps` is a document that may not be well formed.
    """
    found: list[tuple[dict[str, Any], tuple[Any, ...]]] = []
    _collect(steps, ("steps",), found)
    if not found:
        return None
    return _explain([step for step, _ in found]), found[0][1]


def _collect(steps: Any, at: tuple[Any, ...], found: list[tuple[dict[str, Any], tuple]]) -> None:
    if not isinstance(steps, list):
        return
    for index, step in enumerate(steps):
        here = (*at, index)
        if is_stale(step):
            found.append((step, (*here, moved_keys(step)[0])))
        elif isinstance(step, dict) and step.get("type") == "condition":
            cases = step.get("cases")
            if isinstance(cases, dict):
                for case, branch in cases.items():
                    _collect(branch, (*here, "cases", case), found)
            _collect(step.get("otherwise"), (*here, "otherwise"), found)
