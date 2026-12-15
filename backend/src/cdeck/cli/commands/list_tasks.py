"""`cdeck task list`: the Tasks of a Project, by Column and Label."""

import argparse
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import COLUMNS, task_name

NAME = "list"
HELP = "List a Project's Tasks: those not Done, unless a Column is asked for."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--column", "-c", action="append", choices=COLUMNS, help="only Tasks in this Column"
    )
    parser.add_argument(
        "--label", "-l", action="append", default=[], metavar="NAME", help="only Tasks with it"
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    project = resolve_project(ctx, args.project)
    columns = args.column or [c for c in COLUMNS if c != "done"]
    board = ctx.api.get(f"/projects/{project['id']}/board", all_done="true", with_children="true")
    found = [
        task
        for column in COLUMNS
        if column in columns
        for task in board[column]
        if set(args.label) <= _label_names(task)
    ]
    if args.json:
        ctx.say_json(found)
    elif found:
        ctx.say("\n".join(_line(task) for task in found))
    else:
        ctx.say("No Tasks.")


def _label_names(task: dict[str, Any]) -> set[str]:
    return {label["name"] for label in task["labels"]} | set(task["issue_labels"] or [])


def _line(task: dict[str, Any]) -> str:
    issue = f"#{task['issue_number']}" if task["issue_number"] is not None else "-"
    labels = f"  [{', '.join(sorted(_label_names(task)))}]" if _label_names(task) else ""
    # A Child Task outside Now and Done is stored in Later and has no Column of its own.
    place = "open" if task.get("parent_id") and task["column"] == "later" else task["column"]
    return f"{task_name(task)}  {place}  {issue}  {task['title']}{labels}"
