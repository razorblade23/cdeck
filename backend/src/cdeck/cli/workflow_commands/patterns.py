"""`cdeck workflow patterns`: the Patterns, their Steps and the fields left to fill in."""

import argparse

from cdeck.cli.context import Context

NAME = "patterns"
HELP = "List the Patterns: Steps that go together, and the fields you fill in."
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="print JSON rather than text")


def run(ctx: Context, args: argparse.Namespace) -> None:
    found = ctx.api.get("/workflow-patterns")
    if args.json:
        ctx.say_json(found)
        return
    blocks = []
    for pattern in found:
        steps = ", ".join(f"{step['id']} ({step['type']})" for step in pattern["steps"])
        fill = ", ".join(f"{empty['step']}.{empty['field']}" for empty in pattern["empty"])
        blocks.append(
            f"{pattern['id']}  {pattern['name']}\n"
            f"  {pattern['sentence']}\n"
            f"  Steps: {steps}\n"
            f"  Fill in: {fill or 'nothing'}"
        )
    ctx.say("\n\n".join(blocks) if blocks else "No Patterns.")
