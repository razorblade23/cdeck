"""`cdeck run list`: the Runs of a Task, or of a Project."""

import argparse
from typing import Any

from cdeck.cli.commands.names import task_id_named
from cdeck.cli.context import Context
from cdeck.cli.projects import resolve_project
from cdeck.cli.run_commands.names import refuse_other_project
from cdeck.cli.run_references import run_name

NAME = "list"
HELP = "List a Task's Runs, newest first; with no Task, a Project's Runs."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "task",
        nargs="?",
        help="T-42, or '#42' for the Linked Task of an Issue. Without it, the Project's Runs: "
        "every unfinished Run and at most 20 finished ones",
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    if args.task is not None:
        task_id = task_id_named(ctx, args.task, args.project)
        if args.project is not None:
            task = ctx.api.get(f"/tasks/{task_id}")
            refuse_other_project(
                ctx, args.project, task["project_id"], f"T-{task_id} is not a Task of the Project"
            )
        found = ctx.api.get(f"/tasks/{task_id}/runs")
    else:
        project = resolve_project(ctx, args.project)
        found = ctx.api.get(f"/projects/{project['id']}/runs")
    if args.json:
        ctx.say_json(found)
    elif found:
        ctx.say("\n".join(_line(item) for item in found))
    else:
        ctx.say("No Runs.")


def _line(item: dict[str, Any]) -> str:
    # A Task's Runs are `RunRead`s, a Project's `ProjectRun`s: the id and Track are named apart.
    run_id = item["id"] if "id" in item else item["run_id"]
    parts = [
        run_name(run_id),
        f"T-{item['task_id']}",
        item["workflow_name"],
        item["state"],
    ]
    if item.get("track"):
        parts.append(f"track {item['track']}")
    parts.append(f"started {item['created_at']}")
    return "  ".join(parts)
