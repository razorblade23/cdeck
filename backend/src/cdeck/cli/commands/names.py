"""What several subcommands share: finding the Task a command is about."""

import argparse

from cdeck.cli.context import Context
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import find_task_id, parse_reference


def task_id_of(ctx: Context, args: argparse.Namespace) -> int:
    ref = parse_reference(args.task)
    return find_task_id(ctx, ref, lambda: resolve_project(ctx, args.project))
