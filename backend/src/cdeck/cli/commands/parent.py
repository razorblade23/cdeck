"""`cdeck task parent`: put a Task under a Parent Task, or take it out."""

import argparse

from cdeck.cli.commands.names import task_named, task_of
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.json_output import task_json
from cdeck.cli.references import task_name

NAME = "parent"
HELP = "Put a Task under a Parent Task, or with --remove take it out of its parent."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument("parent", nargs="?", help="the Parent Task, T-40 or '#40'")
    parser.add_argument("--remove", "-r", action="store_true", help="take it out of its parent")


def run(ctx: Context, args: argparse.Namespace) -> None:
    if args.remove == (args.parent is not None):
        raise CliError(
            "Name the Parent Task to put it under, or use --remove alone to take it out."
        )
    task_id = task_of(ctx, args)["id"]
    parent_id = None if args.remove else task_named(ctx, args.parent, args.project)["id"]
    task = ctx.api.put(f"/tasks/{task_id}/parent", {"parent_id": parent_id})
    if args.json:
        ctx.say_json(task_json(task))
    elif parent_id is None:
        ctx.say(f"{task_name(task)}: no parent")
    else:
        ctx.say(f"{task_name(task)}: under T-{task['parent_number']}")
