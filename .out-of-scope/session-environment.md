# Cleaning the environment Sessions inherit

cdeck does not remove its own variables from the environment it gives tmux.

## Why this is out of scope

cdeck is meant to run as a service, and the inheritance mainly bites when it is run by hand during development. How the service is set up avoids what cdeck itself would add:

- Start `backend/.venv/bin/cdeck` rather than `uv run cdeck`, so that no virtualenv is added to `PATH`.
- Put `CDECK_*` settings in `backend/.env`, which is never exported, rather than in the unit's environment.

What was seen with tmux 3.6:

- A tmux server that cdeck starts takes on cdeck's whole environment, which windows opened later on it get too.
- A new Session gets cdeck's `PATH` even when the server was already running.
- A server that already holds such variables keeps them until it is restarted.

## Prior requests

- #47: "Sessions inherit cdeck's environment when cdeck starts the tmux server"
