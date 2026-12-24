"""`cdeck task move`: between Later and Next. Now and Done are not for an Agent to choose."""

import argparse

from cdeck.cli.commands.names import task_of
from cdeck.cli.context import Context
from cdeck.cli.json_output import task_json
from cdeck.cli.project_tasks import place_name
from cdeck.cli.references import task_name

NAME = "move"
HELP = "Move a Task to Later or Next, at the bottom of it."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument("column", choices=("later", "next"))


def run(ctx: Context, args: argparse.Namespace) -> None:
    task = ctx.api.post(
        f"/tasks/{task_of(ctx, args)['id']}/move", {"column": args.column, "position": 1_000_000}
    )
    if args.json:
        ctx.say_json(task_json(task))
    else:
        ctx.say(f"{task_name(task)}: {place_name(task)}")
