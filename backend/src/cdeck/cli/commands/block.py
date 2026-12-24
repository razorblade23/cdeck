"""`cdeck task block`: make a Task Blocked by others, or stop it."""

import argparse

from cdeck.cli.commands.names import task_named, task_of
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.json_output import task_json
from cdeck.cli.references import task_name

NAME = "block"
HELP = "Make a Task Blocked by others with --by, and with --remove stop it."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument(
        "--by", action="append", default=[], metavar="TASK", help="the blocker; may be repeated"
    )
    parser.add_argument("--remove", "-r", action="store_true", help="take these blockers away")


def run(ctx: Context, args: argparse.Namespace) -> None:
    if not args.by:
        raise CliError("No blocker given. Name the Tasks it is to be Blocked by with --by T-41.")
    task_id = task_of(ctx, args)["id"]
    blocker_ids = [task_named(ctx, text, args.project)["id"] for text in args.by]
    task = None
    for blocker_id in blocker_ids:
        if args.remove:
            task = ctx.api.delete(f"/tasks/{task_id}/blockers/{blocker_id}")
        else:
            task = ctx.api.post(f"/tasks/{task_id}/blockers", {"blocker_id": blocker_id})
    if args.json:
        ctx.say_json(task_json(task))
    else:
        waits = ", ".join(task_name(b) for b in task["blocked_by"]) or "none"
        ctx.say(f"{task_name(task)}: Blocked by {waits}")
