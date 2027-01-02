"""The local context a Step's text may name by `{{ open_issues }}`, `{{ files }}`, `{{ commits }}`
and `{{ glossary }}` (ADR-0032), `{{ kinds }}` and `{{ areas }}`, the values Triage may give a
Task's Assessment (ADR-0061), `{{ history }}`, what the Task's Runs have done so far
(`history.py`), `{{ parallel_work }}`, what other unfinished Tasks' branches change
(ADR-0068, `parallel_work.py`), `{{ open_tasks }}`, the other unfinished Tasks themselves, and
`{{ your_words }}`, what you said in the Run (ADR-0076, `your_words.py`). `{{ blocked_by }}`, the
Task's open blockers, and `{{ tasks_folder }}` are in `other_tasks.py` (ADR-0089).

A Model step on a local Backend has no tools (ADR-0028), so what it should know of the Project is
written into its prompt. All of it is the Project's own and local: Issues as Sync last saw them,
`git` on the working directory, and its `GLOSSARY.md`. Nothing here calls GitHub or fetches, and
none of it fails a Step: what can't be read is said in the text instead.
"""

from pathlib import Path

from sqlmodel import Session, col, select

from cdeck.board import areas, kinds, task_numbers
from cdeck.board.labels import read_labels
from cdeck.board.models import Project, Task
from cdeck.git import Git, GitError
from cdeck.workflows.history import history
from cdeck.workflows.models import Run, Step
from cdeck.workflows.other_tasks import blocked_by
from cdeck.workflows.parallel_work import parallel_work
from cdeck.workflows.your_words import your_words

MAX_OPEN_ISSUES = 200
MAX_OPEN_TASKS = 200
MAX_FILES = 300
COMMIT_COUNT = 20
MAX_GLOSSARY_CHARACTERS = 8000
GLOSSARY_FILE = "GLOSSARY.md"


def context_value(
    name: str, db: Session, git: Git, run: Run, project: Project, step: Step | None = None
) -> str:
    """The text `{{ <name> }}` stands for in the Run's Project. `name` is one of
    `files.CONTEXT_REFERENCES` but `tasks_folder`, which `other_tasks.folder_request` fills, and
    `step` the one whose text is filled in, which only `your_words` looks at.
    """
    if name == "open_issues":
        return open_issues(db, run, project)
    if name == "files":
        return files(git, project.working_dir)
    if name == "commits":
        return commits(git, project.working_dir)
    if name == "glossary":
        return glossary(project.working_dir)
    if name == "kinds":
        return kinds.offered_text(project.kinds)
    if name == "areas":
        return areas.offered_text(project.areas)
    if name == "history":
        return history(db, run)
    if name == "parallel_work":
        return parallel_work(db, git, db.get_one(Task, run.task_id), project)
    if name == "open_tasks":
        return open_tasks(db, run, project)
    if name == "blocked_by":
        return blocked_by(db, run.task_id)
    if name == "your_words":
        return your_words(db, run, step)
    raise ValueError(f"{name!r} is not a context reference.")


def open_issues(db: Session, run: Run, project: Project) -> str:
    """The Project's other open Issues as Sync last saw them, one `#<number> <title> [labels]`
    to a line, by number, the labels being cdeck's own Labels on their Tasks. The Run's own Issue
    and Task are left out.
    """
    query = (
        select(Task)
        .where(
            Task.project_id == project.id,
            col(Task.issue_number).is_not(None),
            Task.issue_state == "open",
            Task.id != run.task_id,
        )
        .order_by(col(Task.issue_number))
    )
    tasks = [task for task in db.exec(query) if task.issue_number != run.issue_number]
    if not tasks:
        return "(no other open Issues)"
    own = read_labels(db, [task.id for task in tasks])
    lines = []
    for task in tasks:
        names = [label.name for label in own[task.id]]
        labels = f" [{', '.join(names)}]" if names else ""
        lines.append(f"#{task.issue_number} {task.title}{labels}")
    return _capped(lines, MAX_OPEN_ISSUES)


def open_tasks(db: Session, run: Run, project: Project) -> str:
    """The Project's other unfinished Tasks, one `T-<number> <title>` to a line, by number. The
    Run's own Task is left out.
    """
    query = (
        select(Task)
        .where(Task.project_id == project.id, Task.column != "done", Task.id != run.task_id)
        .order_by(col(Task.number))
    )
    lines = [
        f"{task_numbers.name(task.number)} {' '.join(task.title.split())}"
        for task in db.exec(query)
    ]
    return _capped(lines, MAX_OPEN_TASKS) if lines else "(no other open Tasks)"


def files(git: Git, directory: str) -> str:
    """The files git tracks in the working directory, one path to a line."""
    try:
        paths = git.tracked_files(directory)
    except GitError as error:
        return f"(no files: {_short(error)})"
    return _capped(paths, MAX_FILES) if paths else "(no files: none are tracked)"


def commits(git: Git, directory: str) -> str:
    """The subjects of the last commits at the working directory's HEAD, each after its short
    hash.
    """
    try:
        found = git.recent_commits(directory, COMMIT_COUNT)
    except GitError as error:
        return f"(no commits: {_short(error)})"
    return "\n".join(found) if found else "(no commits: there are none yet)"


def glossary(directory: str) -> str:
    """The working directory's `GLOSSARY.md`, cut where it is long."""
    try:
        text = (Path(directory) / GLOSSARY_FILE).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return f"(no {GLOSSARY_FILE})"
    except OSError as error:
        return f"(no {GLOSSARY_FILE}: {_short(error)})"
    if len(text) <= MAX_GLOSSARY_CHARACTERS:
        return text
    more = len(text) - MAX_GLOSSARY_CHARACTERS
    return f"{text[:MAX_GLOSSARY_CHARACTERS]}\n[… cut, {more} more characters]"


def _capped(lines: list[str], limit: int) -> str:
    if len(lines) <= limit:
        return "\n".join(lines)
    return "\n".join([*lines[:limit], f"and {len(lines) - limit} more"])


def _short(error: Exception) -> str:
    """Why in one short line."""
    return " ".join(str(error).split())[:200]
