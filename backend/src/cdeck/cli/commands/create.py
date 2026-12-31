"""`cdeck task create`: a new Local Task in a Project, with Labels if asked."""

import argparse

from cdeck.cli.commands.names import task_named
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.json_output import task_json
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import task_name

NAME = "create"
HELP = "Create a Task and print its number."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("title", help="what the Task is called")
    parser.add_argument(
        "--body", "-b", help="the text of the Task; `-` reads it from standard input"
    )
    parser.add_argument(
        "--label", "-l", action="append", default=[], metavar="NAME", help="a Label to set"
    )
    parser.add_argument("--parent", metavar="TASK", help="the Parent Task to create it under")
    parser.add_argument(
        "--blocked-by",
        action="append",
        default=[],
        metavar="TASK",
        help="a Task it waits on; may be repeated",
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    body = ctx.stdin.read() if args.body == "-" else args.body
    if not args.title.strip():
        raise CliError("The title is empty. Give the Task a title.")
    project = resolve_project(ctx, args.project)
    # Named before anything is made; the API checks them all before it makes the Task.
    graph: dict = {"blocked_by": [task_named(ctx, t, args.project)["id"] for t in args.blocked_by]}
    if args.parent is not None:
        graph["parent_id"] = task_named(ctx, args.parent, args.project)["id"]
    task = ctx.api.post(
        f"/projects/{project['id']}/tasks", {"title": args.title, "body": body, **graph}
    )
    for name in args.label:
        try:
            task = ctx.api.post(f"/tasks/{task['id']}/labels", {"name": name})
        except CliError as error:
            raise CliError(
                f"{task_name(task)} was created, but its Label {name!r} was not set: "
                f"{error.message}"
            ) from error
    if args.json:
        ctx.say_json(task_json(task))
    else:
        ctx.say(task_name(task))
    if task["column"] == "intake":
        # Not on standard output, which is the number alone, for a script to take.
        ctx.warn(f"{task_name(task)} is in Intake until the person takes it on in cdeck.")
