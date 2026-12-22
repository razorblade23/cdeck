"""One module for each `cdeck project` subcommand (ADR-0065). A module has `NAME`, `HELP`,
`add_arguments` and `run`; add it to `PROJECT_COMMANDS` to have it offered.
"""

from cdeck.cli.project_commands import draft, show

PROJECT_COMMANDS = (show, draft)
