"""`cdeck task finish`: a Task to Done, which never ends a Session."""

import argparse

from cdeck.cli.commands.names import task_id_of
from cdeck.cli.context import Context
from cdeck.cli.references import task_name

NAME = "finish"
HELP = "Move a Task to Done; with --wontfix, as one that will not be done."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument("--wontfix", action="store_true", help="also set the `wontfix` Label")


def run(ctx: Context, args: argparse.Namespace) -> None:
    task = ctx.api.post(f"/tasks/{task_id_of(ctx, args)}/finish", {"wontfix": args.wontfix})
    if args.json:
        ctx.say_json(task)
    else:
        ctx.say(f"{task_name(task)}: done" + (" (wontfix)" if args.wontfix else ""))
