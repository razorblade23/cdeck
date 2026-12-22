"""Areas (ADR-0061): the subsystems of one Project, as an ordered list of a name and a
description each, kept on the Project and saved whole. Areas differ from Project to Project.

An Area's name follows the rules of a Track's name; its description has at most 300 characters.
"""

from collections.abc import Iterator
from typing import Any

from sqlmodel import Session

from cdeck.board import tracks
from cdeck.board.errors import RuleViolation
from cdeck.board.models import Project
from cdeck.board.routing import TrackRule
from cdeck.board.users import users_of


def checked(areas: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The list as it is kept: names lowercased, descriptions on one line. Raises InvalidInput
    with the reason for a name or description that can't be accepted, or a name used twice.
    """
    return tracks.checked_entries(
        areas,
        "Area",
        "area",
        "areas",
        "Say what the {name} Area covers.",
        "What the {name} Area covers has at most {most} characters.",
    )


def names(project: Project) -> list[str]:
    """The names of the Project's Areas, in order."""
    return [area["name"] for area in project.areas]


def offered_text(areas: list[dict[str, str]]) -> str:
    """What `{{ areas }}` stands for: one `name: description` line per Area."""
    if not areas:
        return "(this Project has no Areas: give none)"
    return "\n".join(f"{area['name']}: {area['description']}" for area in areas)


def save(session: Session, project: Project, areas: list[dict[str, Any]]) -> None:
    """Replace the Project's Areas, in the given order. It doesn't commit: it is a step of
    `update_project`, which saves the Project whole. Raises InvalidInput for an invalid list,
    and RuleViolation for one that drops an Area in use, naming up to three of its users.
    """
    kept = checked(areas)
    for refusal in in_use_refusals(session, project, kept):
        raise refusal
    project.areas = kept


def in_use_refusals(
    session: Session,
    project: Project,
    kept: list[dict[str, str]],
    rules: list[TrackRule] | None = None,
) -> Iterator[RuleViolation]:
    """As `kinds.in_use_refusals`, for the Areas."""
    still = {a["name"] for a in kept}
    return tracks.in_use_refusals(
        [name for name in names(project) if name not in still],
        lambda name: users_of(session, "areas", name, project, rules),
        "Area",
        "area",
    )
