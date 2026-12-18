"""One module for each `cdeck run` subcommand, all read-only (ADR-0013, ADR-0016, ADR-0036). A
module has `NAME`, `HELP`, `add_arguments` and `run`; add it to `RUN_COMMANDS` to have it offered.
"""

from cdeck.cli.run_commands import list_runs, log, show

RUN_COMMANDS = (list_runs, show, log)
