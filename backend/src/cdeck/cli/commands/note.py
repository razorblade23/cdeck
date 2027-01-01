"""`cdeck task note`: add a Note to a Task."""

import argparse
from typing import Any

from cdeck.cli.commands.names import task_of
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.json_output import without_task_ids
from cdeck.cli.references import task_name
from cdeck.note_category import CATEGORIES, CDECK_CATEGORIES, ONE_CURRENT, PLAIN

NAME = "note"
HELP = "Add a Note to a Task. Without TEXT, or with `-`, it is read from standard input."
# The Categories anyone may give a Note.
_OFFERED = [category for category in CATEGORIES if category not in CDECK_CATEGORIES]


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    parser.add_argument("text", nargs="?", help="the Note; `-` or nothing reads standard input")
    parser.add_argument(
        "--category",
        metavar="CATEGORY",
        help=f"what the Note holds: {', '.join(_OFFERED[:-1])} or {_OFFERED[-1]}; without one, "
        "a plain Note",
    )
    parser.add_argument(
        "--supersedes",
        metavar="NOTE",
        type=int,
        action="append",
        help="the number of a Note the new one supersedes; may be repeated",
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    check_category(args.category)
    text = ctx.stdin.read() if args.text in (None, "-") else args.text
    if not text.strip():
        raise CliError("The Note is empty. Give it some text, or pipe it in.")
    task = task_of(ctx, args)
    body: dict[str, Any] = {"text": text}
    if args.category is not None:
        body["category"] = args.category
    if args.supersedes:
        body["supersedes"] = args.supersedes
    note = ctx.api.post(f"/tasks/{task['id']}/notes", body)
    older = _others_of_its_category(ctx, task, note) if not args.supersedes else []
    if args.json:
        ctx.say_json(without_task_ids(note))
    else:
        ctx.say(f"{task_name(task)}: Note {note['id']} added")
    tell = ctx.warn if args.json else ctx.say
    for old in older:
        tell(_how_to_mark(task, old, note))


def check_category(category: str | None) -> None:
    if category is not None and category not in (*CATEGORIES, PLAIN):
        raise CliError(f"There is no Category {category!r}. Use {', '.join(_OFFERED)} or {PLAIN}.")


def _others_of_its_category(
    ctx: Context, task: dict[str, Any], note: dict[str, Any]
) -> list[dict[str, Any]]:
    if note["category"] not in ONE_CURRENT:
        return []
    return [
        other
        for other in ctx.api.get(f"/tasks/{task['id']}/notes")
        if other["id"] != note["id"]
        and other["category"] == note["category"]
        and other["superseded"] is None
    ]


def _how_to_mark(task: dict[str, Any], old: dict[str, Any], new: dict[str, Any]) -> str:
    start = f"{task_name(task)} already has a current {new['category']}: Note {old['id']}."
    if old["author"] == "user":
        return f"{start} It is the user's, so only the user can mark it as Superseded."
    return (
        f"{start} If Note {new['id']} replaces it, run "
        f"`cdeck task mark {old['id']} --superseded-by {new['id']}`."
    )
