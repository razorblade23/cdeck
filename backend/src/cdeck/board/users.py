"""What still uses a Kind or an Area (ADR-0061), for the refusal to remove it."""

from typing import Literal

from sqlmodel import Session, col, select

from cdeck.board.models import Project, Task
from cdeck.board.routing import TrackRule

Part = Literal["kinds", "areas"]


def users_of(
    session: Session,
    part: Part,
    name: str,
    project: Project,
    rules: list[TrackRule] | None = None,
) -> list[str]:
    """What in the Project uses its Kind (`part` is `kinds`) or Area (`areas`), each as a short
    name for the refusal: a Task whose Assessment has it, `T-12` (Done too, and whether or not the
    Project is archived), and a Track whose rules name it. Other Projects don't count.
    The Tracks are `rules`, or the Project's own: those of a Draft, say.
    """
    tasks = (
        select(Task.number, Task.kind, Task.areas)
        .where(Task.project_id == project.id)
        .order_by(col(Task.id))
    )
    users = [
        f"T-{number}"
        for number, kind, areas in session.exec(tasks)
        if (kind == name if part == "kinds" else name in areas)
    ]
    users += [
        f"the {rule.name} Track"
        for rule in (project.track_rules if rules is None else rules)
        if (held := getattr(rule, part)) is not None and name in held
    ]
    return users
