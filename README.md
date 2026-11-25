# cdeck

A self-hosted personal kanban board that runs a Claude Code session behind each task. Single user, reachable only over Tailscale. See [`project_plan.md`](project_plan.md) for the full design.

## Stack

- **Backend** (`backend/`): FastAPI, SQLModel/SQLite, managed with [uv](https://docs.astral.sh/uv/).
- **Frontend** (`frontend/`): Vite + React + TypeScript, TanStack Query.

In production FastAPI serves the built frontend, so the whole app is one process.

## Requirements

Python 3.12+, uv, Node 24+, tmux. Syncing Issues needs the [GitHub CLI](https://cli.github.com/) (`gh`), logged in with `gh auth login`.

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

> **Security:** the terminal endpoints are effectively a shell on this machine. Bind to localhost or a Tailscale address only, and never expose the app publicly.
