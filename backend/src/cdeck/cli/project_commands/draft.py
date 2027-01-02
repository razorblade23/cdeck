"""`cdeck project draft`: submit a Project's Kinds, Areas and Tracks as a Draft for the person
to look over (ADR-0065). Nothing changes until they save it.
"""

import argparse
import json
from pathlib import Path
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.project_commands.show import never_match_lines
from cdeck.cli.projects import resolve_project

NAME = "draft"
HELP = "Submit Kinds, Areas and Tracks as a Draft for the person to save."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", help="a JSON file, as `cdeck project show --json` prints")
    parser.add_argument("--reason", required=True, help="why, in a sentence, for the person")


def run(ctx: Context, args: argparse.Namespace) -> None:
    lists = _read(ctx, args.path)
    if not args.reason.strip():
        raise CliError("The reason is empty: say with --reason why you are drafting this.")
    project = resolve_project(ctx, args.project)
    draft = ctx.api.post(
        "/project-drafts", {**lists, "project_id": project["id"], "reason": args.reason}
    )
    summary = ctx.api.get(f"/project-drafts/{project['id']}/summary")
    if args.json:
        ctx.say_json(
            {
                **draft,
                "blocks_save": summary["blocks_save"],
                "never_match": summary["never_match"],
                "starts_on": summary["starts_on"],
                "starts_off": summary["starts_off"],
                "merges_on": summary["merges_on"],
                "merges_off": summary["merges_off"],
                "priorities_changed": summary["priorities_changed"],
            }
        )
        return
    lines = [
        f"Submitted a Draft of the Kinds, Areas and Tracks of {project['name']}. Nothing changes "
        "until the person saves it: they will find it in Edit project."
    ]
    for what, key in (("Start when taken on", "starts"), ("May merge without you", "merges")):
        for way in ("on", "off"):
            if names := summary[f"{key}_{way}"]:
                lines += ["", f"Saving it turns {way} {what} for: {', '.join(names)}."]
    if summary["priorities_changed"]:
        names = ", ".join(summary["priorities_changed"])
        lines += ["", f"Saving it changes the Priority of: {names}."]
    if summary["blocks_save"]:
        lines += ["", "It can't be saved as things are:"]
        lines += [f"  {reason}" for reason in summary["blocks_save"]]
    if summary["never_match"]:
        lines += ["", *never_match_lines(draft["tracks"], summary["never_match"])]
    ctx.say("\n".join(lines))


def _read(ctx: Context, given: str) -> dict[str, Any]:
    path = Path(given)
    if not path.is_absolute():
        path = Path(ctx.cwd) / path
    try:
        lists = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CliError(f"No file at {given}: give the path of the JSON file.") from None
    except (OSError, UnicodeDecodeError) as error:
        raise CliError(f"Cannot read {given} as text ({error}): give a JSON file.") from None
    except json.JSONDecodeError as error:
        raise CliError(f"{given} is not JSON ({error}).") from None
    if not isinstance(lists, dict):
        raise CliError(f"{given} must hold a JSON object, with kinds, areas or tracks.")
    # These two come from the command line, which must not be silently overridden.
    for key in ("project_id", "reason"):
        if key in lists:
            raise CliError(f"{given} has the field {key!r}, which a Draft's file does not take.")
    return lists
