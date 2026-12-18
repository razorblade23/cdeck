"""What the `cdeck run` subcommands share: finding the Run a command is about."""

import argparse
from typing import Any

from cdeck.cli.commands.names import task_id_named
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.projects import resolve_project
from cdeck.cli.run_references import parse_run_reference, run_name


def find_run(ctx: Context, args: argparse.Namespace) -> dict[str, Any]:
    """The Run (a `RunRead`) that `args.target` names, refused if it is in another Project than the
    one `--project` names.
    """
    ref = parse_run_reference(args.target)
    if ref.task is not None:
        task_id = task_id_named(ctx, args.target, args.project)
        runs = ctx.api.get(f"/tasks/{task_id}/runs")
        if not runs:
            raise CliError(f"{ref.task} has no Runs.")
        run = runs[0]
    else:
        run = ctx.api.get(f"/runs/{ref.number}")
    if args.project is not None:
        project = resolve_project(ctx, args.project)
        if run["project_id"] != project["id"]:
            raise CliError(f"{run_name(run['id'])} is not a Run of the Project {args.project!r}.")
    return run
