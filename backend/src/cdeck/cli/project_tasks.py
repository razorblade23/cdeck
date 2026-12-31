"""What the command reads of Tasks, in one place: a Project's Tasks (the board spans every Project
in Now, so a Task is the Project's only if it says so), their Labels and where they are.
"""

from typing import Any

from cdeck.cli.context import Context

COLUMNS = ("now", "next", "later", "done")


def project_tasks(ctx: Context, project: dict[str, Any]) -> list[dict[str, Any]]:
    """The Tasks of the Project, Child Tasks and Done included, by Column and then by position,
    with those in Intake, which the board doesn't list, last.
    """
    board = ctx.api.get(f"/projects/{project['id']}/board", all_done="true", with_children="true")
    listed = [
        task for column in COLUMNS for task in board[column] if task["project_id"] == project["id"]
    ]
    return listed + ctx.api.get(f"/projects/{project['id']}/tasks", column="intake")


def label_names(task: dict[str, Any]) -> list[str]:
    """The names of cdeck's own Labels of the Task, not those its Issue has or had."""
    return [label["name"] for label in task["labels"]]


def has_labels(task: dict[str, Any], wanted: list[str]) -> bool:
    """Whether the Task has all of these Labels, told apart without regard to case."""
    have = {name.lower() for name in label_names(task)}
    return all(name.lower() in have for name in wanted)


def place_name(task: dict[str, Any]) -> str:
    """Where the Task is: its Column, but a Child Task stored in Later is `open`, inside its
    Parent Task.
    """
    return "open" if task.get("parent_id") and task["column"] == "later" else task["column"]
