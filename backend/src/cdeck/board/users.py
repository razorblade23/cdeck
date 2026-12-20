"""What still uses a Kind or an Area (ADR-0061), for the refusal to remove it."""

from typing import Literal

from sqlmodel import Session, col, select

from cdeck.board.models import Project, Task

Part = Literal["kinds", "areas"]


def users_of(session: Session, part: Part, name: str, project: Project | None = None) -> list[str]:
    """What uses the Kind (`part` is `kinds`) or Area (`areas`), each as a short name for the
    refusal: a Task whose Assessment has it, `T-12` (Done too, and in archived Projects), and a
    Track whose rules name it. An Area is a Project's own, so `project` is given for it and only
    that Project is looked at; without one, every Project is, and a Track is named with its
    Project.
    """
    tasks = select(Task.id, Task.kind, Task.areas).order_by(col(Task.id))
    if project is not None:
        tasks = tasks.where(Task.project_id == project.id)
    elif part == "kinds":
        tasks = tasks.where(Task.kind == name)
    users = [
        f"T-{task_id}"
        for task_id, kind, areas in session.exec(tasks)
        if (kind == name if part == "kinds" else name in areas)
    ]
    projects = (
        [project]
        if project is not None
        else session.exec(select(Project).order_by(col(Project.id)))
    )
    for each in projects:
        of = "" if project is not None else f" of {each.name}"
        users += [
            f"the {rule.name} Track{of}"
            for rule in each.track_rules
            if (held := getattr(rule, part)) is not None and name in held
        ]
    return users
