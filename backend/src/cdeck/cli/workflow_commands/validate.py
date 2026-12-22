"""`cdeck workflow validate`: cdeck's own check of a file on disk, through the id-less endpoint."""

import argparse
from pathlib import Path
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError

NAME = "validate"
HELP = "Check a Workflow file, wherever it is, and print each Step's sentence and Reads."
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", help="the file to check; it need not be in the Workflows directory")
    parser.add_argument("--json", action="store_true", help="print JSON rather than text")


def _place(location: dict[str, Any] | None) -> str:
    """Where in the file, in words: the Step by its place in `steps`, then each branch and the
    index in it, then the field.
    """
    if not location:
        return "the file"
    parts: list[str] = []
    step = location["step"]
    if step:
        parts.append(f"steps[{step[0]}]")
        rest = step[1:]
        for branch, index in zip(rest[0::2], rest[1::2], strict=False):
            if branch == "otherwise":
                name = "otherwise"
            elif branch == "steps":  # a Repeat's body
                name = "repeat steps"
            else:
                name = f"case {branch}"
            parts.append(f"{name}[{index}]")
    field = ".".join(str(part) for part in location["field"])
    if field:
        parts.append(field)
    return " > ".join(parts) or "the file"


def run(ctx: Context, args: argparse.Namespace) -> int:
    """Exit code 1 when the file is invalid, with the errors on standard output."""
    path = Path(args.path)
    if not path.is_absolute():
        path = Path(ctx.cwd) / path
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise CliError(f"No file at {args.path}: give the path of the Workflow file.") from None
    except (OSError, UnicodeDecodeError) as error:
        raise CliError(f"Cannot read {args.path} as text ({error}): give a YAML file.") from None
    checked = ctx.api.post("/workflow-check", {"text": text, "id": path.stem})
    code = 1 if checked["error"] else 0
    if args.json:
        ctx.say_json(checked)
        return code
    if checked["error"]:
        place = _place(checked["location"])
        lines = [f"Invalid: {args.path}", f"Error at {place}: {checked['error']}"]
    else:
        lines = [f"Valid: {args.path}"]
        lines += [f"Warning: {warning}" for warning in checked["warnings"]]
    lines += ["", "Steps:"]
    for step_id, sentence in checked["sentences"].items():
        lines.append(f"  {step_id}  {sentence}")
        reads = checked["reads"].get(step_id) or []
        if reads:
            lines.append(f"    Reads: {', '.join(reads)}")
    if not checked["sentences"]:
        lines.append("  none")
    ctx.say("\n".join(lines))
    return code
