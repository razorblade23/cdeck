"""What the `cdeck run` subcommands share: finding the Run or Step a command is about."""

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
    refuse_other_project(
        ctx, args.project, run["project_id"], f"{run_name(run['id'])} is not a Run of the Project"
    )
    return run


def refuse_other_project(
    ctx: Context, project_name: str | None, project_id: int, refusal: str
) -> None:
    """Refuse, with `refusal` and the Project's name, what belongs to another Project than the one
    `--project` names. Nothing is refused when `--project` is not given.
    """
    if project_name is None:
        return
    if project_id != resolve_project(ctx, project_name)["id"]:
        raise CliError(f"{refusal} {project_name!r}.")


def step_named(run: dict[str, Any], key: str) -> dict[str, Any]:
    """The Step of `run` whose key is `key`, refused with the Run's Step keys if there is none."""
    for step in run["steps"]:
        if step["key"] == key:
            return step
    keys = ", ".join(step["key"] for step in run["steps"]) or "none"
    raise CliError(f"{run_name(run['id'])} has no Step {key!r}. Its Steps are: {keys}.")
