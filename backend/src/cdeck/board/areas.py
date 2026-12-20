"""Areas (ADR-0061): the subsystems of one Project, as an ordered list of a name and a
description each, kept on the Project and saved whole. Areas differ from Project to Project.

An Area's name follows the rules of a Track's name; its description has at most 300 characters.
"""

from typing import Any

from sqlmodel import Session, col, select

from cdeck.board import tracks
from cdeck.board.errors import InvalidInput, RuleViolation
from cdeck.board.models import Project, Task
from cdeck.board.tracks import MAX_DESCRIPTION


def checked(areas: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The list as it is kept: names lowercased, descriptions on one line. Raises InvalidInput
    with the reason for a name or description that can't be accepted, or a name used twice.
    """
    kept: list[dict[str, str]] = []
    for area in areas:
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
        kept.append({"name": name, "description": description})
    return kept


def offered_text(areas: list[dict[str, str]]) -> str:
    """What `{{ areas }}` stands for: one `name: description` line per Area."""
    if not areas:
        return "(this Project has no Areas: give none)"
    return "\n".join(f"{area['name']}: {area['description']}" for area in areas)


def users_of(session: Session, project: Project, name: str) -> list[str]:
    """What uses the Area, as names to show: a Task of the Project whose Assessment has it,
    `T-12` (Done too), and a Track of the Project's rules that names it.
    """
    rows = session.exec(
        select(Task.id, Task.areas).where(Task.project_id == project.id).order_by(col(Task.id))
    )
    users = [f"T-{task_id}" for task_id, held in rows if name in held]
    users += [
        f"the {rule.name} Track"
        for rule in project.track_rules
        if rule.areas is not None and name in rule.areas
    ]
    return users


def save(session: Session, project: Project, areas: list[dict[str, Any]]) -> None:
    """Replace the Project's Areas, in the given order. Raises InvalidInput for an invalid list,
    and RuleViolation for one that drops an Area in use, naming up to three of its users.
    """
    kept = checked(areas)
    still = {a["name"] for a in kept}
    for old in project.areas:
        if old["name"] in still:
            continue
        users = users_of(session, project, old["name"])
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
