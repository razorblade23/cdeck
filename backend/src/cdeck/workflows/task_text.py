"""The text of a Task that a Run is approved with and `{{ task }}` shows (ADR-0013, ADR-0036).

A Linked Task's is its Issue's title, body and Comments, as GitHub has them, and its Notes. A Local
Task's is its title, body and Notes, all read from cdeck, so nothing is read from GitHub for it.
"""

from collections.abc import Collection
from dataclasses import replace
from typing import Any

from sqlmodel import Session

from cdeck import stopwatch
from cdeck.board import kept_issues, notes, task_numbers
from cdeck.board.models import Note, Task
from cdeck.board.projects import get_project, require_repo
from cdeck.github import GitHub
from cdeck.workflows import approval, rendering
from cdeck.workflows.models import Run


def held_note(db: Session, note: Note) -> approval.HeldNote:
    """The Note as it is now, as a Run holds it."""
    # A Note is named by its number alone here, unlike in `cli.note_lines`: this is part of the
    # text you approve, which the browser compares, and no Step is given a Superseded Note to open.
    superseded_by = None
    if note.superseded_by_note_id is not None:
        superseded_by = f"Note {note.superseded_by_note_id}"
    elif note.superseded_by_task_id is not None:
        superseded_by = task_numbers.name_of(db, note.superseded_by_task_id)
    return approval.HeldNote(note.author, note.text, note.id, note.category, superseded_by)


def notes_of(db: Session, task_id: int) -> tuple[approval.HeldNote, ...]:
    """The Task's Notes, oldest first, Superseded ones included."""
    return tuple(held_note(db, note) for note in notes.list_notes(db, task_id))


def issue_moved(run: Run, task: Task) -> bool:
    """Whether the Task is no longer linked to the Issue the Run holds. A Run of a Task that was
    Local when it began holds none, and goes on after the Task was Linked or Published: what it
    then holds is the Task's text as it is, its Issue included.
    """
    return run.issue_number is not None and task.issue_number != run.issue_number


def local_text(db: Session, task: Task) -> approval.TaskText:
    """A Local Task's text as it is now: its title, body and Notes, all read from cdeck."""
    assert task.id is not None
    return approval.TaskText(
        number=None,
        url=None,
        title=task.title,
        body=task.body or "",
        comments=(),
        notes=notes_of(db, task.id),
    )


def read(db: Session, github: GitHub, task: Task, *, by_number: bool = False) -> approval.TaskText:
    """The Task's text as it is now. For a Linked Task the Issue is read from GitHub, by its
    number if `by_number` (`approval.read_open_issue`), and must be open: raises RuleViolation if
    it is not and UpstreamFailure if it can't be read.
    """
    assert task.id is not None
    if task.issue_number is None:
        return local_text(db, task)
    repo, number, task_id = (
        require_repo(get_project(db, task.project_id)),
        task.issue_number,
        task.id,
    )
    db.commit()  # no transaction stays open while GitHub is read
    with stopwatch.spending(stopwatch.GITHUB):
        issue = approval.read_issue(github, repo, number, by_number=by_number)
    return replace(issue, notes=notes_of(db, task_id))


def read_in_intake(
    db: Session,
    github: GitHub,
    task: Task,
    since: int,
    *,
    from_kept: bool = False,
    shared: bool = True,
) -> tuple[approval.TaskText, bool]:
    """As `read`, by number, for a Task in Intake, whose Issue and Comments are kept as read
    (`kept_issues`). With `from_kept`, what is kept is the answer if there is any, and GitHub is
    not asked; the second value says whether it was. `since` and `shared` are as `KeptIssues.read`
    has them.
    """
    assert task.id is not None
    if task.issue_number is None:
        return local_text(db, task), False
    repo, number, task_id = (
        require_repo(get_project(db, task.project_id)),
        task.issue_number,
        task.id,
    )
    db.commit()  # no transaction stays open while GitHub is read
    kept = kept_issues.of(db)
    found = kept.get(repo, number) if from_kept else None
    was_kept = found is not None
    if found is None:
        with stopwatch.spending(stopwatch.GITHUB):
            found = kept.read(
                task_id,
                repo,
                number,
                since,
                lambda: approval.read_open_issue(github, repo, number, by_number=True),
                shared=shared,
            )
    return replace(approval.text_of(*found), notes=notes_of(db, task_id)), was_kept


def held_text(text: approval.TaskText) -> dict[str, Any]:
    """The fields of a Run that hold the text it was approved with."""
    fields: dict[str, Any] = {"task_title": text.title, "task_notes": text.as_notes()}
    if text.number is None:
        return {**fields, "task_body": text.body}
    return {
        **fields,
        "issue_number": text.number,
        "issue_url": text.url,
        "issue_title": text.title,
        "issue_body": text.body,
        "issue_comments": text.as_comments(),
    }


def held(db: Session, run: Run, categories: Collection[str] | None = None) -> str:
    """The Task's text as the Run holds it, which is what `{{ task }}` shows. `categories` narrows
    its Notes, as `rendering.task_text` says.
    """
    if run.issue_number is not None:
        heading, title, body = f"Issue #{run.issue_number}", run.issue_title, run.issue_body
    else:
        heading, title, body = (
            f"Task {task_numbers.name_of(db, run.task_id)}",
            run.task_title,
            run.task_body,
        )
    return rendering.task_text(
        heading, title, body, run.task_notes, run.issue_comments, assessment_line(run), categories
    )


def assessment_line(run: Run) -> str | None:
    """What the Run recorded of the Task's Assessment and Track as it began, for `{{ task }}`;
    None for a Run on an untriaged Task.
    """
    if not run.assessment:
        return None
    areas = ", ".join(run.assessment["areas"]) or "none"
    return (
        f"Assessment: Kind {run.assessment['kind']}, Effort {run.assessment['effort']}, "
        f"Areas {areas}. Track: {run.track}."
    )


def hold_text(run: Run, text: approval.TaskText | None) -> None:
    """Have the Run hold this text instead, as a Retry or an Accept that was approved does."""
    for name, value in held_text(text).items() if text is not None else ():
        setattr(run, name, value)


def approved_fields(title: str, body: str) -> dict[str, Any]:
    """The fields of a Child Run that hold the title and body cdeck approved for its Task, and no
    Comments or Notes.
    """
    return {"task_title": title, "task_body": body}
