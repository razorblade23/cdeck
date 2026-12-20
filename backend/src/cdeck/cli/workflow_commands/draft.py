"""`cdeck workflow draft`: submit the text of a file as a Draft for the person to look over
(ADR-0060). Nothing is saved as a Workflow and nothing runs until they save it.
"""

import argparse
from pathlib import Path

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError

NAME = "draft"
HELP = "Submit a Workflow file as a Draft for the person to save; nothing runs until they do."
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "path", help="the file with the whole text; its name (without .yaml) is the id"
    )
    parser.add_argument(
        "--workflow",
        metavar="ID",
        help="the existing Workflow file this changes; without it the Draft is a new file",
    )
    parser.add_argument("--reason", required=True, help="why, in a sentence, for the person")
    parser.add_argument("--json", action="store_true", help="print JSON rather than text")


def run(ctx: Context, args: argparse.Namespace) -> None:
    path = Path(args.path)
    if not path.is_absolute():
        path = Path(ctx.cwd) / path
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise CliError(f"No file at {args.path}: give the path of the Workflow file.") from None
    except (OSError, UnicodeDecodeError) as error:
        raise CliError(f"Cannot read {args.path} as text ({error}): give a YAML file.") from None
    if not args.reason.strip():
        raise CliError("The reason is empty: say with --reason why you are drafting this.")
    if args.workflow:
        file_id = args.workflow
        version = ctx.api.get(f"/workflow-files/{file_id}")["version"]
    else:
        file_id, version = path.stem, None
    draft = ctx.api.post(
        "/workflow-drafts",
        {"id": file_id, "text": text, "version": version, "reason": args.reason},
    )
    if args.json:
        ctx.say_json(draft)
        return
    what = "a new file" if draft["is_new"] else "a change to it"
    ctx.say(
        f"Submitted a Draft of the Workflow file {draft['file_id']} ({what}). "
        "Nothing runs until the person saves it: they will find it in the Workflows tab."
    )
