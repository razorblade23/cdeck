"""`cdeck workflow list`: the Workflow files."""

import argparse

from cdeck.cli.context import Context

NAME = "list"
HELP = "List the Workflow files that name your Project (every file, run by hand outside a Session)."
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="print JSON rather than text")


def run(ctx: Context, args: argparse.Namespace) -> None:
    found = ctx.api.get_as_session_or_person("/workflows")
    if args.json:
        ctx.say_json(found)
    elif found:
        ctx.say("\n".join(_line(item) for item in found))
    else:
        ctx.say("No Workflow files.")


def _line(item: dict) -> str:
    parts = [item["id"]]
    if item["name"] and item["name"] != item["id"]:
        parts.append(item["name"])
    if item["projects"]:
        parts.append("Projects: " + ", ".join(item["projects"]))
    if not item["usable"]:
        parts.append(f"unusable: {item['unusable_reason']}")
    return "  ".join(parts)
