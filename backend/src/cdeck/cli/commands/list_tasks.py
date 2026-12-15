"""`cdeck task list`: the Tasks of a Project, by Column and Label."""

import argparse
from typing import Any

from cdeck.cli.commands.names import task_id_named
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
    parser.add_argument("--parent", metavar="TASK", help="only the direct Child Tasks of this Task")
    parser.add_argument(
        "--ready",
        action="store_true",
        help="only what can be picked up: open, not Blocked, not a Parent Task with open "
        "Child Tasks, and not Claimed, with a live Session or with an unfinished Run",
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    project = resolve_project(ctx, args.project)
    columns = args.column or [c for c in COLUMNS if c != "done"]
    if args.parent is not None or args.ready:
        found = ctx.api.get(
            f"/projects/{project['id']}/tasks",
            **_graph_query(ctx, args, columns),
        )
        found = [task for task in found if set(args.label) <= _label_names(task)]
        _say(ctx, args, found)
        return
    board = ctx.api.get(f"/projects/{project['id']}/board", all_done="true", with_children="true")
    found = [
        task
        for column in COLUMNS
        if column in columns
        for task in board[column]
        if set(args.label) <= _label_names(task)
    ]
    _say(ctx, args, found)


def _graph_query(ctx: Context, args: argparse.Namespace, columns: list[str]) -> dict[str, Any]:
    """The Tasks in the order they were made, which a ticket list keeps. Child Tasks outside Now
    and Done are stored in Later, so asking for Later asks for them too.
    """
    query: dict[str, Any] = {"column": columns}
    if args.parent is not None:
        query["parent_id"] = task_id_named(ctx, args.parent, args.project)
    if args.ready:
        query["ready"] = "true"
    return query


def _say(ctx: Context, args: argparse.Namespace, found: list[dict[str, Any]]) -> None:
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
