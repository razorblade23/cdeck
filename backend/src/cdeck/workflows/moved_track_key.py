"""What a step's `track:` became (ADR-0061): `assess:`.

Triage no longer names a Track. It describes the Task, and the Project's Tracks route it. A file
written before that, whose steps still have `track:`, is refused with what to write instead, told
before the schema, which would only say that the key is not allowed. There is no automatic
rewrite of a file.
"""

from typing import Any

EXPLANATION = (
    "`track` is now `assess`. Triage no longer names a Track: it describes the Task, and the "
    "Project's Tracks decide where it goes. Declare what the step's output says of the Task as "
    "`assess: {when: {...}, kind: <field>, effort: <field>, areas: <field>, reason: <field>}`, "
    "each naming a field of the step's `output`. See docs/workflows/tracks.md."
)


def first_in(steps: Any) -> tuple[str, tuple[Any, ...]] | None:
    """The explanation, and the place in the file of the first `track` key of this list of Steps
    and the branches of the Conditions among them; None if there is none. `steps` is a document
    that may not be well formed.
    """
    return _find(steps, ("steps",))


def _find(steps: Any, at: tuple[Any, ...]) -> tuple[str, tuple[Any, ...]] | None:
    if not isinstance(steps, list):
        return None
    for index, step in enumerate(steps):
        here = (*at, index)
        if not isinstance(step, dict):
            continue
        if "track" in step:
            return f"Step {step.get('id')!r}: {EXPLANATION}", (*here, "track")
        if step.get("type") == "condition":
            cases = step.get("cases")
            branches = (
                [(case, branch) for case, branch in cases.items()]
                if isinstance(cases, dict)
                else []
            )
            for case, branch in branches:
                if found := _find(branch, (*here, "cases", case)):
                    return found
            if found := _find(step.get("otherwise"), (*here, "otherwise")):
                return found
    return None
