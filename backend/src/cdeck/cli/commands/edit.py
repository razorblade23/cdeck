"""`cdeck task edit`: the title and text of a Local Task."""

import argparse

from cdeck.cli.commands.names import task_of
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.json_output import task_json
from cdeck.cli.references import task_name

NAME = "edit"
HELP = "Change the title or text of a Local Task."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument("--title", "-t", help="the new title")
    parser.add_argument(
        "--body",
        "-b",
        help="the new text, which replaces the old; `-` reads it from standard input",
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    if args.title is None and args.body is None:
        raise CliError("Nothing to change. Give --title, --body or both.")
    if args.title is not None and not args.title.strip():
        raise CliError("The title is empty. Give the Task a title.")
    body = ctx.stdin.read() if args.body == "-" else args.body
    changes = {}
    if args.title is not None:
        changes["title"] = args.title
    if body is not None:
        changes["body"] = body
    task = ctx.api.patch(f"/tasks/{task_of(ctx, args)['id']}", changes)
    if args.json:
        ctx.say_json(task_json(task))
    else:
        ctx.say(task_name(task))
