"""`cdeck task list`: the Tasks of a Project, by Column and Label."""

import argparse
from typing import Any

from cdeck.cli.commands.names import task_named
from cdeck.cli.context import Context
from cdeck.cli.json_output import task_json
from cdeck.cli.project_tasks import COLUMNS, has_labels, label_names, place_name, project_tasks
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import task_name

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
        found = [task for task in found if has_labels(task, args.label)]
        _say(ctx, args, found)
        return
    found = [
        task
        for task in project_tasks(ctx, project)
        if task["column"] in columns and has_labels(task, args.label)
    ]
    _say(ctx, args, found)


def _graph_query(ctx: Context, args: argparse.Namespace, columns: list[str]) -> dict[str, Any]:
    """The Tasks in the order they were made, which a ticket list keeps. Child Tasks outside Now
    and Done are stored in Later, so asking for Later asks for them too.
    """
    query: dict[str, Any] = {"column": columns}
    if args.parent is not None:
        query["parent_id"] = task_named(ctx, args.parent, args.project)["id"]
    if args.ready:
        query["ready"] = "true"
    return query


def _say(ctx: Context, args: argparse.Namespace, found: list[dict[str, Any]]) -> None:
    if args.json:
        ctx.say_json([task_json(task) for task in found])
    elif found:
        ctx.say("\n".join(_line(task) for task in found))
    else:
        ctx.say("No Tasks.")


def _line(task: dict[str, Any]) -> str:
    issue = f"#{task['issue_number']}" if task["issue_number"] is not None else "-"
    names = label_names(task)
    labels = f"  [{', '.join(sorted(names))}]" if names else ""
    return f"{task_name(task)}  {place_name(task)}  {issue}  {task['title']}{labels}"
