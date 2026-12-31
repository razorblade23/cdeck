"""The `cdeck` command of a Session: `cdeck task ...` and, to read a Run `cdeck run ...`, the
Workflow files `cdeck workflow ...` or a Project's lists `cdeck project ...`.

It starts fast, so it imports nothing of the server.
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from typing import Any, TextIO

from cdeck.cli.address import cdeck_url
from cdeck.cli.api import Api, RequestsTransport, Transport
from cdeck.cli.commands import COMMANDS
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.project_commands import PROJECT_COMMANDS
from cdeck.cli.run_commands import RUN_COMMANDS
from cdeck.cli.workflow_commands import WORKFLOW_COMMANDS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cdeck",
        description="Work with cdeck's Tasks (`task`), read their Runs (`run`) and the Workflow "
        "files (`workflow`), and read or propose a Project's Kinds, Areas and Tracks (`project`) "
        "from a Session.",
    )
    groups = parser.add_subparsers(dest="group", metavar="task|run|workflow|project", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--project",
        "-p",
        metavar="NAME",
        help="the Project, by name; by default the one the current directory belongs to",
    )
    common.add_argument("--json", action="store_true", help="print JSON rather than text")
    _add_group(groups, common, "task", "create, show, list and change Tasks", COMMANDS)
    _add_group(groups, common, "run", "read a Task's Runs, Steps, output and logs", RUN_COMMANDS)
    _add_group(groups, common, "workflow", "read the Workflow files", WORKFLOW_COMMANDS)
    _add_group(
        groups, common, "project", "read and propose Kinds, Areas and Tracks", PROJECT_COMMANDS
    )
    return parser


def _add_group(
    groups: Any, common: argparse.ArgumentParser, name: str, help: str, modules: Sequence[Any]
) -> None:
    group = groups.add_parser(name, help=help)
    commands = group.add_subparsers(dest="command", metavar="COMMAND", required=True)
    for module in modules:
        takes_options = getattr(module, "TAKES_OPTIONS", True)
        sub = commands.add_parser(
            module.NAME, help=module.HELP, parents=[common] if takes_options else []
        )
        module.add_arguments(sub)
        sub.set_defaults(run=module.run)


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    transport: Transport | None = None,
) -> int:
    """Runs the command and returns its exit code: 0, 1 for what went wrong or what a command
    returns (an invalid file), 2 for a command line that is not
    understood. The rest is for a test to replace.
    """
    env = os.environ if env is None else env
    stderr = stderr or sys.stderr
    args = build_parser().parse_args(argv)
    try:
        api = Api(cdeck_url(env), transport or RequestsTransport(), env.get("CDECK_SESSION_TASK"))
        ctx = Context(
            api, cwd or os.getcwd(), env, stdin or sys.stdin, stdout or sys.stdout, stderr
        )
        code = args.run(ctx, args)
    except CliError as error:
        print(f"cdeck: {error.message}", file=stderr)
        return error.exit_code
    return code or 0
