"""`cdeck task note`: add a Note to a Task."""

import argparse

from cdeck.cli.commands.names import task_id_of
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.references import task_name

NAME = "note"
HELP = "Add a Note to a Task. Without TEXT, or with `-`, it is read from standard input."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument("text", nargs="?", help="the Note; `-` or nothing reads standard input")


def run(ctx: Context, args: argparse.Namespace) -> None:
    text = ctx.stdin.read() if args.text in (None, "-") else args.text
    if not text.strip():
        raise CliError("The Note is empty. Give it some text, or pipe it in.")
    task_id = task_id_of(ctx, args)
    note = ctx.api.post(f"/tasks/{task_id}/notes", {"text": text})
    if args.json:
        ctx.say_json(note)
    else:
        ctx.say(f"{task_name({'id': task_id})}: Note {note['id']} added")
