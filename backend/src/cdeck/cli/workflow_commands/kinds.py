"""`cdeck workflow kinds`: every Step kind, grouped, with a one-line description."""

import argparse

from cdeck.cli.context import Context
from cdeck.cli.workflow_commands.step_kinds import one_line, read_kinds

NAME = "kinds"
HELP = "List the Step kinds by group, each with a one-line description."
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="print JSON rather than text")


def run(ctx: Context, args: argparse.Namespace) -> None:
    kinds = read_kinds(ctx)
    if args.json:
        ctx.say_json(kinds)
        return
    lines: list[str] = []
    group = None
    for kind in kinds:
        if kind["group"] != group:
            group = kind["group"]
            lines += ([""] if lines else []) + [f"{group}:"]
        lines.append(f"  {kind['name']}  {one_line(kind['description'])}")
    ctx.say("\n".join(lines))
