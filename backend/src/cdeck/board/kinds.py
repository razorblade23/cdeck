"""Kinds (ADR-0064): what sort of work a Task is, as an ordered list of a name and a description
each, kept on the Project and saved whole. Kinds differ from Project to Project, but every one has
the built-in `technical` and `human`, first, which can't be removed or renamed; their descriptions
can be changed.

A Kind's name follows the rules of a Track's name; its description has at most 300 characters. A
built-in one whose description is the shipped one is stored without it, so that a better default
reaches it.
"""

from collections.abc import Iterator
from typing import Any

from sqlmodel import Session

from cdeck.board import tracks
from cdeck.board.built_in_kinds import BUILT_IN, DEFAULT_DESCRIPTIONS
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project
from cdeck.board.routing import TrackRule
from cdeck.board.users import users_of


def checked(kinds: list[dict[str, Any]]) -> list[dict[str, str | None]]:
    """The list as it is stored: names lowercased, descriptions on one line, the built-in Kinds
    first. Raises InvalidInput with the reason for a name or description that can't be accepted,
    or a name used twice, and RuleViolation for a list that lacks a built-in Kind.
    """
    kept = tracks.checked_entries(
        kinds,
        "Kind",
        "kind",
        "kinds",
        "Say what the {name} Kind is for.",
        "What the {name} Kind is for has at most {most} characters.",
    )
    by_name = {kind["name"]: kind["description"] for kind in kept}
    for name in BUILT_IN:
        if name not in by_name:
            raise RuleViolation(
                "kind_built_in", f"The {name} Kind is built in: it can't be removed or renamed."
            )
    built_in = [
        {
            "name": name,
            "description": None if by_name[name] == DEFAULT_DESCRIPTIONS[name] else by_name[name],
        }
        for name in BUILT_IN
    ]
    return built_in + [kind for kind in kept if kind["name"] not in BUILT_IN]


def names(project: Project) -> list[str]:
    """The names of the Project's Kinds, in order."""
    return [kind["name"] for kind in project.kinds]


def offered_text(kinds: list[dict[str, Any]]) -> str:
    """What `{{ kinds }}` stands for: one `name: description` line per Kind."""
    return "\n".join(f"{kind['name']}: {kind['description']}" for kind in kinds)


def save(session: Session, project: Project, kinds: list[dict[str, Any]]) -> None:
    """Replace the Project's Kinds, in the given order. It doesn't commit: it is a step of
    `update_project`, which saves the Project whole. Raises InvalidInput for an invalid list,
    and RuleViolation for one that drops a built-in Kind or a Kind in use, naming up to three of
    its users.
    """
    kept = checked(kinds)
    for refusal in in_use_refusals(session, project, kept):
        raise refusal
    project.stored_kinds = kept


def in_use_refusals(
    session: Session,
    project: Project,
    kept: list[dict[str, Any]],
    rules: list[TrackRule] | None = None,
) -> Iterator[RuleViolation]:
    """A refusal for each of the Project's Kinds that the list `kept` drops while it is in use:
    by a Task, or by one of the Tracks `rules` (the Project's own where None).
    """
    still = {kind["name"] for kind in kept}
    return tracks.in_use_refusals(
        [name for name in names(project) if name not in still],
        lambda name: users_of(session, "kinds", name, project, rules),
        "Kind",
        "kind",
    )
