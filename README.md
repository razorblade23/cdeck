# cdeck

A self-hosted personal kanban board that runs a Claude Code session behind each task. Single user, reachable only over Tailscale. See [`project_plan.md`](project_plan.md) for the full design.

## Stack

- **Backend** (`backend/`): FastAPI, SQLModel/SQLite, managed with [uv](https://docs.astral.sh/uv/).
- **Frontend** (`frontend/`): Vite + React + TypeScript, TanStack Query.

In production FastAPI serves the built frontend, so the whole app is one process.

## Requirements

Python 3.12+, uv, Node 24+, tmux. Sessions need [Claude Code](https://claude.com/claude-code) (`claude`). Syncing Issues needs the [GitHub CLI](https://cli.github.com/) (`gh`), logged in with `gh auth login`.

## Development

```sh
make install
make dev-backend    # terminal 1: API on http://127.0.0.1:8420
make dev-frontend   # terminal 2: UI on http://127.0.0.1:5173 (proxies /api, /ws, /hooks)
```

After changing API endpoints, regenerate the frontend types while the backend is running:

```sh
make gen-api
```

Lint and test:

```sh
make lint
make test
```

## Running it for real

```sh
make serve          # builds the frontend, then serves everything on :8420
```

Settings come from `CDECK_*` environment variables or `backend/.env` (see `.env.example`).

## Sessions

**Start** on a Card runs `claude` in the Project's working directory, in a tmux session named `task-<task id>` on your default tmux server. Join it with the command shown on the Card, such as `tmux attach -t '=task-1'`. The tmux session closes when Claude Code exits. A Start takes a few seconds: if Claude Code exits in that time, the Start fails, the board stays as it was and what Claude Code printed is shown.

**Sessions** in the header counts the live Sessions of all Projects and opens a list of them with their attach commands. The commands work in any shell on this machine, including one reached over SSH or mosh, as the same user. **Stop** ends a Session and leaves its Task where it is.

A Project has at most one Session at a time. A Start in a busy Project is refused, naming the Task that holds the Session, and offers **Stop it and continue**, which after your confirmation stops that Session and Starts the new one. If the new one then fails to launch, the old one stays stopped.

- Claude Code starts with your own settings. cdeck adds no permission flags; put any extra `claude` arguments in `CDECK_CLAUDE_ARGS`, for example `CDECK_CLAUDE_ARGS=--permission-mode plan`. The starting prompt of a Linked Task contains the Issue's text, which on a public repo someone else may have written, so choose the permission mode with that in mind.
- `tmux` and `claude` must be on the `PATH` of the cdeck process.

### Under systemd

By default (`KillMode=control-group`), stopping a service also kills a tmux server that the service started, and every Session with it. To keep Sessions alive when cdeck stops or restarts, set this in the unit:

```ini
[Service]
KillMode=process
```

Also check the unit's `PATH` (it often lacks `~/.local/bin`, where `claude` may live), and don't set `PrivateTmp=true`: cdeck and the tmux server must see the same temporary directory.

> **Security:** the terminal endpoints are effectively a shell on this machine. Bind to localhost or a Tailscale address only, and never expose the app publicly.
