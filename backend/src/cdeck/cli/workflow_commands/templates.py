"""`cdeck workflow templates`: the Starting points cdeck ships, and one's text (ADR-0060)."""

import argparse

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError

NAME = "templates"
HELP = "List the Starting points, or print one's text."
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("name", nargs="?", help="a Starting point; without it, list them all")
    parser.add_argument("--json", action="store_true", help="print JSON rather than text")


def run(ctx: Context, args: argparse.Namespace) -> None:
    points = ctx.api.get("/starting-points")
    if args.name is None:
        if args.json:
            ctx.say_json(points)
        else:
            ctx.say("\n".join(_line(p) for p in points) or "No Starting points.")
        return
    point = next((p for p in points if p["id"] == args.name), None)
    if point is None:
        names = ", ".join(p["id"] for p in points)
        raise CliError(f"No Starting point named {args.name}. Use one of: {names}.")
    text = ctx.api.get_text(f"/starting-points/{args.name}")
    if args.json:
        ctx.say_json({**point, "text": text})
    else:
        ctx.say(text.rstrip("\n"))


def _line(point: dict) -> str:
    needs = point["needs"]
    parts = [point["id"], point["description"]]
    wanted = []
    if needs["skills"]:
        wanted.append("skills " + ", ".join(needs["skills"]))
    if needs["grants"]:
        wanted.append("Grants " + ", ".join(needs["grants"]))
    if needs["parallel_sessions"]:
        wanted.append("parallel Sessions")
    parts.append("Needs: " + ("; ".join(wanted) or "nothing"))
    return "  ".join(parts)
