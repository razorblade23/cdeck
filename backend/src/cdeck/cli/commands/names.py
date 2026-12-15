"""What several subcommands share: finding the Task a command is about."""

import argparse

from cdeck.cli.context import Context
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import find_task_id, parse_reference


def task_id_of(ctx: Context, args: argparse.Namespace) -> int:
    ref = parse_reference(args.task)
    return find_task_id(ctx, ref, lambda: resolve_project(ctx, args.project))


def task_id_named(ctx: Context, text: str, project_name: str | None) -> int:
    """The id of the Task a `T-42` or `#42` names, as another argument than the command's own."""
    return find_task_id(ctx, parse_reference(text), lambda: resolve_project(ctx, project_name))
