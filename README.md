# cdeck

A self-hosted personal kanban board that runs a [Claude Code](https://claude.com/claude-code) session behind each task. It lives on your own dev machine, is built for a single user, and can be reached from your other devices over Tailscale.

It is for staying focused across several projects: the board makes the next task obvious, limits how much is in progress at once, and shows which Claude session is waiting on you.

> **Security:** cdeck has no login, and its terminal is effectively a shell on your machine. Bind it to localhost or a Tailscale address only, and never expose it publicly.

## What it does

- **A small board.** Now, Next, Later and Done for each project, with a limit on how many tasks can be in Now.
- **GitHub Issues.** Syncs a project's issues onto its board and shows their comments.
- **Ideas.** Capture one in seconds without leaving what you are doing, and sort it later.
- **Claude Code per task.** [Start, stop and resume a session](docs/sessions.md) from a card, or attach to it with `tmux`. [Choose the model](docs/sessions.md#choosing-a-model) when you start a session or a workflow.
- **The real terminal in your browser**, with [image pasting](docs/terminal.md#images) and a read-only mode.
- **Know when you are needed.** Each session shows whether it is working, ready or needs input, and can [notify you](docs/notifications.md).
- **Pick up where you left off** with automatic [handoff notes](docs/handoff-notes.md) and a [Focus view](docs/focus-view.md) of the current task.
- **Several tasks at once** in one project, each in its own [git worktree](docs/worktrees.md), from which you can [open a draft Pull request](docs/worktrees.md#opening-a-pull-request).
- **Workflows.** Run a pipeline of [agent steps on a task](docs/workflows/README.md), such as triage and then implement, and [create and edit it in the browser](docs/workflows/using.md#editing-a-workflow-file).
- **Phone friendly.** A [phone layout](docs/phone.md), installable to your home screen.

## What it is not

- Not for teams: no multiple users, permissions or public hosting.
- Not a replacement for GitHub Issues. The board is a view and a workflow on top of them.
- Not a general project management tool: no sprints, estimates or reports.

## Requirements

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node 24+
- tmux
- Claude Code (`claude`), for sessions; or Codex (`codex`, logged in), which [Start can run instead](docs/sessions.md#codex)
- The [GitHub CLI](https://cli.github.com/) (`gh`), logged in with `gh auth login`, for syncing issues
- git 2.31 or newer, for worktrees

## Run it

```sh
make install
make serve          # builds the frontend, then serves everything on :8420
```

Then open <http://127.0.0.1:8420>. Settings come from `CDECK_*` environment variables or `backend/.env`; see [`.env.example`](.env.example).

To reach it from your phone or another machine, use [`tailscale serve`](docs/setup.md#over-tailscale-with-https), never `tailscale funnel`. To keep it running, see [running it under systemd](docs/setup.md#under-systemd).

## Development

The backend (`backend/`) is FastAPI with SQLModel and SQLite. The frontend (`frontend/`) is Vite, React and TypeScript with TanStack Query. In production FastAPI serves the built frontend, so the whole app is one process.

```sh
make install
make dev-backend    # terminal 1: API on http://127.0.0.1:8420
make dev-frontend   # terminal 2: UI on http://127.0.0.1:5173 (proxies /api, /ws)
```

After changing API endpoints, regenerate the frontend types while the backend is running:

```sh
make gen-api
```

Lint and test:

```sh
make lint
make test           # the backend's tests, and the frontend's
```

## Documentation

[`docs/`](docs/README.md) describes in detail how cdeck behaves and works. Terms such as Task, Session and Handoff note are defined in [`GLOSSARY.md`](GLOSSARY.md).
