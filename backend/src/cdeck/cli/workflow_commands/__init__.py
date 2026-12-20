"""One module for each `cdeck workflow` subcommand (ADR-0060). A module has `NAME`, `HELP`,
`add_arguments` and `run`; add it to `WORKFLOW_COMMANDS` to have it offered.

They need no Project: the Workflow files are cdeck's, and an Agent sees only those naming the
Project of its Session.
"""

from cdeck.cli.workflow_commands import (
    draft,
    kind,
    kinds,
    list_files,
    patterns,
    show,
    templates,
    validate,
)

WORKFLOW_COMMANDS = (list_files, show, kinds, kind, validate, patterns, templates, draft)
