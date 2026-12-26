"""Renumber: give a Project's Tasks the numbers 1..n, in the order they were made (T-1011).

The old numbers stay as aliases (`board.task_lookup`), and the mentions of the Project's Tasks in
what cdeck keeps and you may edit are rewritten. No Task's id changes.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlmodel import Session, col, select

from cdeck.board import backups, projects
from cdeck.board.errors import RuleViolation, UpstreamFailure
from cdeck.board.models import Note, Project, Task, TaskAlias
from cdeck.db import lock_out_other_changes
from cdeck.session_host import SessionHost

# A `T-42` as the pages link it (`frontend/src/markdown/markdown.ts`): not glued to a word or a
# path, as in `NOT-42` or `a/T-42`, nor the beginning of a branch name, as in `T-42/fix-it`
# (`branch_name` in `board/worktrees.py`). One in code counts too.
_MENTION = re.compile(r"(?<![\w@#/&.-])T-(\d+)(?![\w-]|/[a-z0-9])", re.ASCII)

KEEPS_OLD_NUMBERS = (
    "Commits and Pull requests",
    "Existing branches and their Worktrees",
    "Files, in a repository or elsewhere, such as exported Tasks",
    "The titles and texts of Linked Tasks, which belong to their Issues on GitHub",
    "Runs, which are records of what happened",
)


@dataclass(frozen=True)
class Mention:
    old: int
    new: int


@dataclass(frozen=True)
class Rewrite:
    """One text with mentions to rewrite, and what it becomes."""

    task_id: int
    task_number: int  # before Renumber
    place: str  # "title", "text", "handoff_note" or "note"
    row: Task | Note
    row_id: int
    column: str
    text: str
    mentions: list[Mention]


@dataclass(frozen=True)
class Plan:
    """What Renumber would change in a Project, read now."""

    tasks: list[Task]  # in the order they were made
    task_ids: list[int]  # theirs, in the same order
    old_numbers: list[int]  # theirs as read, in the same order: the Tasks take new ones
    aliases: list[int]
    rewrites: list[Rewrite]

    @property
    def new_numbers(self) -> range:
        return range(1, len(self.tasks) + 1)


def _rewritten(text: str, new_numbers: dict[int, int]) -> tuple[str, list[Mention]]:
    """The text with each mention of one of these numbers replaced, in one pass."""
    mentions: list[Mention] = []

    def replace(match: re.Match[str]) -> str:
        old = int(match[1])
        if old not in new_numbers:
            return match[0]
        mentions.append(Mention(old, new_numbers[old]))
        return f"T-{new_numbers[old]}"

    return _MENTION.sub(replace, text), mentions


def _plan(db: Session, project_id: int) -> Plan:
    made = select(Task).where(Task.project_id == project_id)
    tasks = list(db.exec(made.order_by(col(Task.created_at), col(Task.id))))
    aliases = list(db.exec(select(TaskAlias).where(TaskAlias.project_id == project_id)))
    by_id = {task.id: task for task in tasks}
    number_of = {task.id: new for new, task in enumerate(tasks, start=1)}
    # A mention of an alias is a mention of its Task too.
    new_numbers = {a.number: number_of[a.task_id] for a in aliases if a.task_id in number_of}
    new_numbers |= {task.number: number_of[task.id] for task in tasks if task.number is not None}

    texts: list[tuple[Task, str, Task | Note, str]] = []
    for task in tasks:
        if task.issue_number is None:
            texts += [(task, "title", task, "title"), (task, "text", task, "body")]
        texts.append((task, "handoff_note", task, "handoff_text"))
    notes = select(Note).where(col(Note.task_id).in_(by_id)).order_by(col(Note.id))
    texts += [(by_id[note.task_id], "note", note, "text") for note in db.exec(notes)]

    rewrites = []
    for task, place, row, column in texts:
        text, mentions = _rewritten(getattr(row, column) or "", new_numbers)
        if mentions:
            rewrites.append(
                Rewrite(task.id, task.number, place, row, row.id, column, text, mentions)
            )
    return Plan(
        tasks,
        [t.id for t in tasks],
        [t.number for t in tasks],
        [a.number for a in aliases],
        rewrites,
    )


def _ensure_allowed(db: Session, host: SessionHost, project: Project, plan: Plan) -> None:
    projects.ensure_not_archived(project)
    projects.ensure_no_live_session(db, host, project.id, "renumbering")
    projects.ensure_no_unfinished_run(db, project.id, "renumber")
    if not plan.tasks:
        raise RuleViolation("renumber_no_tasks", "The Project has no Tasks to renumber.")
    taken = set(plan.old_numbers) | set(plan.aliases)
    overlap = sorted(taken.intersection(plan.new_numbers))
    if overlap:
        raise RuleViolation(
            "renumber_overlap",
            f"The new numbers would be 1 to {len(plan.tasks)}, and T-{overlap[0]} is already a "
            "number or an old number of a Task of this Project, so it could mean two Tasks.",
            project_id=project.id,
        )


def preview(db: Session, host: SessionHost, project_id: int) -> tuple[Plan, RuleViolation | None]:
    """What Renumber would change, and why it would be refused, if it would. Changes nothing."""
    project = projects.get_project(db, project_id)
    plan = _plan(db, project_id)
    try:
        _ensure_allowed(db, host, project, plan)
    except RuleViolation as refusal:
        return plan, refusal
    return plan, None


def renumber(
    db: Session,
    host: SessionHost,
    project_id: int,
    back_up: Callable[[], Path],
) -> tuple[Plan, Path]:
    """Renumber the Project, having made a backup with `back_up`, all in one transaction. Returns
    the plan it carried out, and the backup.
    """
    lock_out_other_changes(db)  # nothing may be made, Started or begun before it is saved
    project = projects.get_project(db, project_id)
    plan = _plan(db, project_id)
    _ensure_allowed(db, host, project, plan)
    backup = back_up()
    for rewrite in plan.rewrites:
        setattr(rewrite.row, rewrite.column, rewrite.text)
        db.add(rewrite.row)
    for new, task, old in zip(plan.new_numbers, plan.tasks, plan.old_numbers, strict=True):
        task.number = new
        db.add(task)
        db.add(TaskAlias(project_id=project_id, number=old, task_id=task.id))
    project.next_task_number = len(plan.tasks) + 1
    db.add(project)
    db.commit()
    return plan, backup


def back_up_first(database_file: str | None, folder: Path | None, project_id: int) -> Path:
    """The backup Renumber begins with, made whether or not the daily ones are on."""
    try:
        if database_file is None:
            raise OSError("the database is not a file")
        return backups.back_up_to_keep(
            database_file,
            folder or backups.default_folder(database_file),
            datetime.now(UTC),
            f"renumber-{project_id}",
        )
    except Exception as error:
        raise UpstreamFailure(
            "backup_failed",
            f"Could not back up the database, so nothing was changed: {error}",
        ) from error
