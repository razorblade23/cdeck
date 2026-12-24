"""`cdeck task export`: Tasks as Markdown files, readable without cdeck."""

import argparse
from pathlib import Path
from typing import Any

from cdeck.cli.commands.names import task_named
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.export_files import render, write_task
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import task_name

NAME = "export"
HELP = "Write Tasks as Markdown files, one for each, into a folder."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", nargs="?", help="T-42, or '#42'; or use --all")
    parser.add_argument(
        "--all", action="store_true", help="every Task of the Project, Done included"
    )
    parser.add_argument(
        "--with-children", action="store_true", help="also every Task below the one named"
    )
    parser.add_argument("--to", required=True, metavar="DIR", help="the folder to write into")


def run(ctx: Context, args: argparse.Namespace) -> None:
    if args.all == (args.task is not None):
        raise CliError("Name one Task (T-42), or use --all for the whole Project, not both.")
    if args.all and args.with_children:
        raise CliError("--with-children is for a Task; --all already takes every Task.")
    if args.all:
        project = resolve_project(ctx, args.project)
        found = ctx.api.get(f"/projects/{project['id']}/tasks")
    else:
        found = _one_with_its_children(ctx, args)
    folder = Path(args.to).expanduser()
    if not folder.is_absolute():
        folder = Path(ctx.cwd) / folder
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise CliError(f"Cannot use {folder} as the folder to export into: {error}.") from error
    results = [_export(ctx, folder, task) for task in found]
    written = [task for task, (state, _) in zip(found, results, strict=True) if state == "written"]
    skipped = [why for state, why in results if state != "written"]
    if args.json:
        ctx.say_json(
            {
                "folder": str(folder),
                "written": [task_name(t) for t in written],
                "left_alone": skipped,
            }
        )
    else:
        ctx.say(f"Wrote {len(written)} Task{'s' if len(written) != 1 else ''} to {folder}.")
    if skipped:
        raise CliError("\n".join(skipped))


def _one_with_its_children(ctx: Context, args: argparse.Namespace) -> list[dict[str, Any]]:
    task_id = task_named(ctx, args.task, args.project)["id"]
    task = ctx.api.get(f"/tasks/{task_id}")
    if not args.with_children:
        return [task]
    every = ctx.api.get(f"/projects/{task['project_id']}/tasks")
    below = {task_id}
    grew = True
    while grew:
        grew = False
        for other in every:
            if other["parent_id"] in below and other["id"] not in below:
                below.add(other["id"])
                grew = True
    return [t for t in every if t["id"] in below]


def _export(ctx: Context, folder: Path, task: dict[str, Any]) -> tuple[str, str | None]:
    notes = ctx.api.get(f"/tasks/{task['id']}/notes")
    return write_task(folder, task, render(task, notes))
