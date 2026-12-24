"""`cdeck run log`: the events of one Attempt."""

import argparse
import json
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.run_commands.names import find_run, step_named
from cdeck.cli.run_references import run_name

NAME = "log"
HELP = "Print an Attempt's log: by default the last 200 events of the failed or last Step."
LAST = 200
LINE_WIDTH = 200


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "target",
        metavar="RUN",
        help="R-17 or 17, or T-42 (or '#42') for the latest Run of that Task",
    )
    parser.add_argument(
        "--step",
        metavar="KEY",
        help="the Step; by default the failed one, else the last that has Attempts",
    )
    parser.add_argument(
        "--attempt", type=int, metavar="N", help="the Attempt's number; by default the last"
    )
    parser.add_argument("--all", action="store_true", help=f"every event, not the last {LAST}")


def run(ctx: Context, args: argparse.Namespace) -> None:
    found = find_run(ctx, args)
    step, attempt = _pick(found, args.step, args.attempt)
    events = ctx.api.get(f"/runs/{found['id']}/attempts/{attempt['id']}/log")["events"]
    left_out = 0 if args.all else max(0, len(events) - LAST)
    shown = events[left_out:]
    if args.json:
        ctx.say_json(shown)
        return
    lines = [
        f"{run_name(found['id'])}, Step {step['key']}, Attempt {attempt['number']} "
        f"({attempt['state']}): {len(events)} events"
    ]
    if left_out:
        lines.append(f"({left_out} earlier events left out; --all prints them)")
    lines += [_line(event) for event in shown]
    ctx.say("\n".join(lines))


def _pick(
    found: dict[str, Any], key: str | None, number: int | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    steps = found["steps"]
    name = run_name(found["id"])
    if key is not None:
        step = step_named(found, key)
    else:
        with_attempts = [s for s in steps if s["attempts"]]
        failed = [s for s in with_attempts if s["state"] == "failed"]
        # The last Step that failed is where the Run ended: one before it, such as a step that
        # writes the Pull request's description, is one it went on past.
        ended = [s for s in steps if s["state"] == "failed"]
        if found["state"] == "failed" and failed and failed[-1] is ended[-1]:
            step = failed[-1]
        elif with_attempts:
            step = with_attempts[-1]
        else:
            raise CliError(f"No Step of {name} has an Attempt.")
    attempts = step["attempts"]
    if not attempts:
        raise CliError(f"The Step {step['key']!r} of {name} has no Attempts.")
    if number is None:
        return step, attempts[-1]
    for attempt in attempts:
        if attempt["number"] == number:
            return step, attempt
    numbers = ", ".join(str(a["number"]) for a in attempts)
    raise CliError(
        f"The Step {step['key']!r} of {name} has no Attempt {number}. Its Attempts are: {numbers}."
    )


def _line(event: dict[str, Any]) -> str:
    text = json.dumps(event, ensure_ascii=False)
    return text if len(text) <= LINE_WIDTH else text[: LINE_WIDTH - 1] + "…"
