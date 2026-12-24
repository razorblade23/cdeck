"""What several subcommands share: finding the Task a command is about."""

import argparse
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import find_task, parse_reference


def task_of(ctx: Context, args: argparse.Namespace) -> dict[str, Any]:
    return task_named(ctx, args.task, args.project)


def task_named(ctx: Context, text: str, project_name: str | None) -> dict[str, Any]:
    """The Task a `T-42` or `#42` names, as the command's own argument or another."""
    return find_task(ctx, parse_reference(text), lambda: resolve_project(ctx, project_name))
