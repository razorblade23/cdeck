"""One module for each `cdeck task` subcommand. A module has `NAME`, `HELP`, `add_arguments` and
`run`; add it to `COMMANDS` to have it offered.
"""

from cdeck.cli.commands import (
    block,
    claim,
    create,
    edit,
    export,
    finish,
    guide,
    label,
    list_tasks,
    move,
    note,
    parent,
    show,
)

COMMANDS = (
    create,
    show,
    list_tasks,
    edit,
    label,
    note,
    move,
    finish,
    parent,
    block,
    export,
    claim,
    guide,
)
