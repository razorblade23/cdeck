"""How a Task is named: `T-42` for any Task, `#42` for the Linked Task of the Project whose Issue
that is.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.project_tasks import project_tasks

_TASK = re.compile(r"[Tt]-([0-9]+)")
_ISSUE = re.compile(r"#([0-9]+)")


@dataclass(frozen=True)
class TaskRef:
    number: int
    is_issue: bool

    def __str__(self) -> str:
        return f"#{self.number}" if self.is_issue else f"T-{self.number}"


def parse_reference(text: str) -> TaskRef:
    if match := _TASK.fullmatch(text):
        return TaskRef(int(match[1]), is_issue=False)
    if match := _ISSUE.fullmatch(text):
        return TaskRef(int(match[1]), is_issue=True)
    raise CliError(
        f"{text!r} does not name a Task. Write T-42 for a Task, or #42 for the Linked Task of "
        "an Issue (quote it, as a shell may take # for a comment)."
    )


def task_name(task: dict[str, Any]) -> str:
    return f"T-{task['number']}"


def find_task(ctx: Context, ref: TaskRef, project: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """The Task, in the Project that `project` gives: a number, as of a Task or of an Issue, is
    unique only there.
    """
    found = project()
    if not ref.is_issue:
        return ctx.api.get(f"/projects/{found['id']}/tasks/by-number/{ref.number}")
    for task in project_tasks(ctx, found):
        if task["issue_number"] == ref.number:
            return task
    raise CliError(
        f"The Project {found['name']!r} has no Task for Issue #{ref.number}. "
        "Sync may not have brought it in yet; list the Tasks with `cdeck task list`."
    )
