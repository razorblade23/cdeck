"""`cdeck task label`: add Labels to a Task, or take them off."""

import argparse

from cdeck.cli.commands.names import task_of
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.json_output import task_json
from cdeck.cli.references import task_name

NAME = "label"
HELP = "Add Labels to a Task, and with --remove take them off."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument("names", nargs="*", metavar="NAME", help="Labels to add")
    parser.add_argument(
        "--remove", "-r", action="append", default=[], metavar="NAME", help="a Label to take off"
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    if not args.names and not args.remove:
        raise CliError("No Label given. Name Labels to add, or use --remove NAME.")
    task_id = task_of(ctx, args)["id"]
    task = None
    for name in args.remove:
        task = ctx.api.delete(f"/tasks/{task_id}/labels", name=name)
    for name in args.names:  # last, so that a Triage label that is added is the one that stays
        task = ctx.api.post(f"/tasks/{task_id}/labels", {"name": name})
    names = ", ".join(label["name"] for label in task["labels"]) or "none"
    if args.json:
        ctx.say_json(task_json(task))
    else:
        ctx.say(f"{task_name(task)}: {names}")
