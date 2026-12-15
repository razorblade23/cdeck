# The `cdeck task` command

An Agent in a Session works with cdeck's Tasks through the `cdeck` command, which is a client of cdeck's HTTP API on this machine. It never opens the database. Run with no arguments, `cdeck` still starts the server.

```
cdeck task create TITLE [--body TEXT|-] [--label NAME]...
cdeck task show T-42            # or '#42'
cdeck task list [--column COLUMN]... [--label NAME]...
```

Every subcommand takes `--project NAME` and `--json`.

- **create** makes a Local Task in Later and prints its number, such as `T-42`. `--body -` reads the text from standard input. `--label` may be repeated. If a Label can't be set, the Task still exists and the message says so.
- **show** prints the title and number, the Issue (or that it is a Local Task), the Column, the Labels, the text and, for a Linked Task, the Issue's Comments (without those hidden on GitHub, which it counts). If GitHub can't be reached it says so in place of the Comments.
- **list** prints one line per Task: number, Column, Issue and title, then Labels. Without `--column` it leaves out Done. `--label` and `--column` may be repeated; a Task must have every Label given.

A Task is named `T-42`, or `#42` for the Linked Task of the Project whose Issue that is (quote it in a shell, which may take `#` for a comment).

## Which Project

`--project` names it. Otherwise it is the Project whose working directory holds the current directory, the innermost if one is inside another, or the Project of the Task whose Worktree holds it. `T-42` needs no Project.

## Authorship

Every request says it is an Agent's (`X-Cdeck-Author: agent`), even when you type it. Labels set through the command are recorded as an Agent's.

## Output and errors

Text by default, JSON with `--json`. A failure prints one line to standard error that says what to do, writes nothing to standard output and exits with 1, also when cdeck isn't running. A command line it doesn't understand exits with 2.

## How a Session finds it

cdeck keeps a `bin` directory in its data directory (`~/.local/share/cdeck/bin`) holding only a `cdeck` launcher that runs this installation's Python on the command. It is put at the front of a Session's `PATH`, and works from any directory and with any other virtualenv active. cdeck's own virtualenv is never added to the `PATH`. The Session also gets `CDECK_URL`, the address of cdeck, as the port is configurable. Without it the command uses `CDECK_PORT` or 8420 on `127.0.0.1`.

Agent steps of Runs get neither, and cannot use the command (ADR-0036).
