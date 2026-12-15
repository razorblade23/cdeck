"""One module for each `cdeck task` subcommand. A module has `NAME`, `HELP`, `add_arguments` and
`run`; add it to `COMMANDS` to have it offered.
"""

from cdeck.cli.commands import create, edit, finish, label, list_tasks, move, note, show

COMMANDS = (create, show, list_tasks, edit, label, note, move, finish)
