"""The versions of the Workflow file format (ADR-0063), each with its own rules.

A file says `version:`; that picks the rule set it is checked by. Version 2 admits every version 1
key and adds `guard`, `when` and the `repeat` Step. A version 1 file that uses what only
version 2 has is refused with a problem that says to use version 2, told before the schema, which
would only say that the key or the type is not allowed.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from cdeck.workflows.step_children import child_lists

# What a rule set's `refusal` gives: the problem, and its place in the document.
Refusal = tuple[str, tuple[Any, ...]]


@dataclass(frozen=True)
class RuleSet:
    version: int
    # What the file uses that this version doesn't have, as the first such place; None if none.
    refusal: Callable[[dict], Refusal | None]
    # What is wrong with the file by this version's own rules, as the first such place, found with
    # the rest of the file's meaning; None if nothing is.
    problem: Callable[[dict], Refusal | None]


def rule_set_of(document: dict) -> RuleSet | None:
    """The rules of the version the document names, or None where it names none there is."""
    version = document.get("version")
    # `True == 1`, but `version: true` is no version.
    if isinstance(version, bool):
        return None
    return next((rules for rules in RULE_SETS if rules.version == version), None)


def refusal_in(document: dict) -> Refusal | None:
    """The first thing in the document that its own version doesn't have, with its place."""
    rules = rule_set_of(document)
    return None if rules is None else rules.refusal(document)


def problem_in(document: dict) -> Refusal | None:
    """The first thing wrong with the document by the rules of its own version, with its place."""
    rules = rule_set_of(document)
    return None if rules is None else rules.problem(document)


def _version_1_refusal(document: dict) -> Refusal | None:
    return _first_use(document.get("steps"), ("steps",))


def _version_2_refusal(document: dict) -> Refusal | None:
    # Kept so that each rule set answers both questions, as version 1 does with `_no_problem`.
    return None  # version 2 admits every key there is


def _no_problem(document: dict) -> Refusal | None:
    return None


def _version_2_problem(document: dict) -> Refusal | None:
    from cdeck.workflows import repeat_rules, when_rules  # here: they read `files`

    return repeat_rules.problem(document) or when_rules.problem(document)


def _first_use(steps: Any, at: tuple[Any, ...]) -> Refusal | None:
    """The first `guard` or `when` key, or `repeat` Step, of this list of Steps and the branches of
    the Conditions among them. `steps` is a document that may not be well formed.
    """
    if not isinstance(steps, list):
        return None
    for index, step in enumerate(steps):
        here = (*at, index)
        if not isinstance(step, dict):
            continue
        if "guard" in step:
            what = f"Step {step.get('id')!r} has a `guard`"
            return f"{what}, which needs `version: 2`. Use version 2.", (*here, "guard")
        if "when" in step:
            what = f"Step {step.get('id')!r} has a `when`"
            return f"{what}, which needs `version: 2`. Use version 2.", (*here, "when")
        if step.get("type") == "repeat":
            what = f"Step {step.get('id')!r} is a `repeat` step"
            return f"{what}, which needs `version: 2`. Use version 2.", (*here, "type")
        for inside, branch in child_lists(step):
            if found := _first_use(branch, (*here, *inside)):
                return found
    return None


RULE_SETS = (
    RuleSet(1, _version_1_refusal, _no_problem),
    RuleSet(2, _version_2_refusal, _version_2_problem),
)
VERSIONS = tuple(rules.version for rules in RULE_SETS)
