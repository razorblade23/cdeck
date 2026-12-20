"""`cdeck workflow kind NAME`: one Step kind in full."""

import argparse
import json

from cdeck.cli.context import Context
from cdeck.cli.workflow_commands.step_kinds import find_kind

NAME = "kind"
HELP = "Show a Step kind: description, when to use it, an example and its fields."
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("kind", metavar="NAME", help="a Step kind, as `cdeck workflow kinds` lists")
    parser.add_argument("--json", action="store_true", help="print JSON rather than text")


def run(ctx: Context, args: argparse.Namespace) -> None:
    kind = find_kind(ctx, args.kind)
    if args.json:
        ctx.say_json(kind)
        return
    lines = [f"{kind['name']} ({kind['group']})", "", kind["description"]]
    if kind["use_when"]:
        lines += ["", f"Use it when: {kind['use_when']}"]
    for example in kind["examples"]:
        lines += ["", "Example:", json.dumps(example, indent=2)]
    lines += ["", "Fields:"]
    for field in kind["fields"]:
        head = f"  {field['name']}" + (f" ({field['type']})" if field["type"] else "")
        head += ", required" if field["required"] else ""
        lines.append(f"{head}: {field['description']}" if field["description"] else head)
    ctx.say("\n".join(lines))
