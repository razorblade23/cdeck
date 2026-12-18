"""`cdeck run show`: one Run, its Steps and their Attempts, or one Step's output."""

import argparse
import json
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.run_commands.names import find_run
from cdeck.cli.run_references import run_name

NAME = "show"
HELP = "Show a Run: its Steps with their failures, and their Attempts."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "target",
        metavar="RUN",
        help="R-17 or 17, or T-42 (or '#42') for the latest Run of that Task",
    )
    parser.add_argument(
        "--output",
        metavar="STEP_KEY",
        help="print only the output of this Step, as JSON",
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    found = find_run(ctx, args)
    if args.output is not None:
        step = _step(found, args.output)
        ctx.say(json.dumps(step["output"], indent=2, ensure_ascii=False))
    elif args.json:
        ctx.say_json(found)
    else:
        ctx.say(_text(found))


def _step(found: dict[str, Any], key: str) -> dict[str, Any]:
    for step in found["steps"]:
        if step["key"] == key:
            return step
    keys = ", ".join(step["key"] for step in found["steps"]) or "none"
    raise CliError(f"{run_name(found['id'])} has no Step {key!r}. Its Steps are: {keys}.")


def _text(found: dict[str, Any]) -> str:
    track = ""
    if found["track"]:
        track = f"Track: {found['track']}"
        if found["track_reason"]:
            track += f" ({found['track_reason']})"
    lines = [
        f"{run_name(found['id'])}: T-{found['task_id']} {found['task_title']}",
        f"Workflow: {found['workflow_name']}",
        f"State: {found['state']}",
        *([track] if track else []),
        f"Model: {found['model'] or 'default'}",
        f"Created: {found['created_at']}",
        f"Finished: {found['finished_at'] or 'not yet'}",
        "",
    ]
    shown = [s for s in found["steps"] if s["state"] != "skipped" or s["skip_reason"]]
    if not shown:
        lines.append("Steps: none")
    else:
        lines.append("Steps:")
    for step in shown:
        lines.append(_step_line(step))
        lines += [_attempt_line(a) for a in step["attempts"]]
    return "\n".join(lines)


def _step_line(step: dict[str, Any]) -> str:
    parts = [f"  {step['key']}", step["type"], step["state"]]
    if step["branch"] is not None:
        parts.append(f"branch {step['branch']}")
    elif step["took_otherwise"]:
        parts.append("branch otherwise")
    if step["skip_reason"]:
        parts.append(f"skipped: {step['skip_reason']}")
    if step["failure_reason"] or step["failure_message"]:
        failure = " ".join(x for x in (step["failure_reason"], step["failure_message"]) if x)
        parts.append(f"failed: {failure}")
    return "  ".join(parts)


def _attempt_line(attempt: dict[str, Any]) -> str:
    who = attempt["agent"] + (f" {attempt['model']}" if attempt["model"] else "")
    parts = [f"    attempt {attempt['number']}", attempt["state"]]
    if attempt["reason"]:
        parts.append(f"reason {attempt['reason']}")
    parts.append(who)
    if attempt["turns"] is not None:
        parts.append(f"{attempt['turns']} turns")
    if attempt["duration_ms"] is not None:
        parts.append(f"{attempt['duration_ms'] / 1000:.1f}s")
    if attempt["cost_usd"] is not None:
        parts.append(f"${attempt['cost_usd']:.2f}")
    return "  ".join(parts)
