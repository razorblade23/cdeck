"""`cdeck task mark`: set a Note's Category or its Superseded mark."""

import argparse
import re
from typing import Any

from cdeck.cli import note_lines
from cdeck.cli.commands.note import check_category
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.json_output import without_task_ids
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import find_task, parse_reference

NAME = "mark"
HELP = "Set a Note's Category, or mark it as Superseded or current again."

_NOTE = re.compile(r"[0-9]+")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("note", type=int, help="the Note's number, as `cdeck task show` gives it")
    parser.add_argument(
        "--category", metavar="CATEGORY", help="its Category; `plain` takes the Category off"
    )
    mark = parser.add_mutually_exclusive_group()
    mark.add_argument(
        "--superseded-by",
        metavar="NOTE|TASK",
        help="the number of the Note, or the Task (T-99), that supersedes it",
    )
    mark.add_argument("--current", action="store_true", help="take the Superseded mark off")


def run(ctx: Context, args: argparse.Namespace) -> None:
    check_category(args.category)
    if args.category is None and args.superseded_by is None and not args.current:
        raise CliError("Say what to mark: --category, --superseded-by or --current.")
    body: dict[str, Any] = {}
    if args.category is not None:
        body["category"] = args.category
    if args.current:
        body["current"] = True
    elif args.superseded_by is not None:
        body |= _target(ctx, args)
    note = ctx.api.patch(f"/notes/{args.note}/mark", body)
    if args.json:
        ctx.say_json(without_task_ids(note))
        return
    state = note_lines.superseded_by(note) or "current"
    ctx.say(f"Note {note['id']}: {note['category'] or 'plain'}, {state}")


def _target(ctx: Context, args: argparse.Namespace) -> dict[str, int]:
    text = args.superseded_by
    if _NOTE.fullmatch(text):
        return {"superseded_by_note_id": int(text)}
    ref = parse_reference(text)
    # A `T-99` means the one of the Note's own Project, unless another is named.
    task = find_task(ctx, ref, lambda: _project_of_note(ctx, args))
    return {"superseded_by_task_id": task["id"]}


def _project_of_note(ctx: Context, args: argparse.Namespace) -> dict[str, Any]:
    if args.project is not None:
        return resolve_project(ctx, args.project)
    task_id = ctx.api.get(f"/notes/{args.note}")["task_id"]
    project_id = ctx.api.get(f"/tasks/{task_id}")["project_id"]
    return next(p for p in ctx.api.get("/projects") if p["id"] == project_id)
