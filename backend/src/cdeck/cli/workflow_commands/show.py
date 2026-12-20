"""`cdeck workflow show`: one Workflow file's text and its Steps with their sentences."""

import argparse

from cdeck.cli.context import Context

NAME = "show"
HELP = "Show a Workflow file: its text and a sentence for each Step."
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("workflow", metavar="ID", help="the file name without `.yaml`")
    parser.add_argument("--json", action="store_true", help="print JSON rather than text")


def run(ctx: Context, args: argparse.Namespace) -> None:
    path = f"/workflow-files/{args.workflow}"
    found = ctx.api.get_as_session_or_person(path)
    steps: dict[str, str] = {}
    if found["text"] is not None:
        checked = ctx.api.post_as_session_or_person(f"{path}/validate", {"text": found["text"]})
        steps = checked["sentences"]
    if args.json:
        ctx.say_json({**found, "steps": steps})
        return
    lines = [f"Workflow {found['id']} ({found['file_name']})"]
    if found["name"]:
        lines.append(f"Name: {found['name']}")
    if found["error"]:
        lines.append(f"Error: {found['error']}")
    lines += [
        "",
        "Text:",
        found["text"].rstrip("\n") if found["text"] is not None else "(not text)",
    ]
    lines += ["", "Steps:"]
    lines += [f"  {step_id}  {sentence}" for step_id, sentence in steps.items()] or ["  none"]
    ctx.say("\n".join(lines))
