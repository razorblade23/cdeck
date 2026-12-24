"""`cdeck task claim`: hold a Task for this Session, so that no other takes it up."""

import argparse

from cdeck.cli.commands.names import task_of
from cdeck.cli.context import Context
from cdeck.cli.json_output import task_json
from cdeck.cli.references import task_name

NAME = "claim"
HELP = "Claim a Task for this Session, or with --release let go of it."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument(
        "--release", "-r", action="store_true", help="let go of this Session's Claim on it"
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    task_id = task_of(ctx, args)["id"]
    if args.release:
        task = ctx.api.delete(f"/tasks/{task_id}/claim")
    else:
        task = ctx.api.post(f"/tasks/{task_id}/claim", {})
    if args.json:
        ctx.say_json(task_json(task))
    else:
        ctx.say(f"{task_name(task)}: " + ("released" if args.release else "Claimed"))
