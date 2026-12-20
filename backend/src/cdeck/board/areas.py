"""Areas (ADR-0061): the subsystems of one Project, as an ordered list of a name and a
description each, kept on the Project and saved whole. Areas differ from Project to Project.

An Area's name follows the rules of a Track's name; its description has at most 300 characters.
"""

from typing import Any

from sqlmodel import Session

from cdeck.board import tracks
from cdeck.board.errors import InvalidInput, RuleViolation
from cdeck.board.models import Project
from cdeck.board.tracks import MAX_DESCRIPTION
from cdeck.board.users import users_of


def checked(areas: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The list as it is kept: names lowercased, descriptions on one line. Raises InvalidInput
    with the reason for a name or description that can't be accepted, or a name used twice.
    """
    kept: list[dict[str, str]] = []
    for place, area in enumerate(areas):
        try:
            kept.append(_checked_one(area, kept))
        except InvalidInput as refusal:
            raise refusal.at("areas", place) from None
    return kept


def _checked_one(area: dict[str, Any], kept: list[dict[str, str]]) -> dict[str, str]:
    name = str(area.get("name", "")).strip().lower()
    tracks.check_name(name, "Area", "area", f" ({name!r} does not)")
    if any(a["name"] == name for a in kept):
        raise InvalidInput("area_name_taken", f"There is an Area called {name} already.")
    description = tracks.check_description(
        str(area.get("description", "")),
        f"Say what the {name} Area covers.",
        f"What the {name} Area covers has at most {MAX_DESCRIPTION} characters.",
        "area",
    )
    return {"name": name, "description": description}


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
    still = {a["name"] for a in kept}
    for old in project.areas:
        if old["name"] in still:
            continue
        users = users_of(session, "areas", old["name"], project)
        if users:
            raise RuleViolation(
                "area_in_use",
                tracks.in_use_message(
                    users,
                    "it",
                    f"Can't remove the {old['name']} Area",
                    "Change {them} to another Area first.",
                ),
            )
    project.areas = kept
