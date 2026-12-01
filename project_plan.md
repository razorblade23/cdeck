# Personal Dev Dashboard — Claude Session & Task Board

Nov 24, 2026 · @Josip

## Overview

A self-hosted, personal kanban board that tracks work across my projects and runs a Claude Code session behind each task. It lives on my home dev server, is reachable only over Tailscale, and is built for one user: me.

It grew out of my Discord bridge for Claude Code. The bridge proved that Claude can report status and ask questions somewhere other than the terminal. This board makes that the main workflow: a card is a task, the task has a live Claude session, and the board shows where my attention should go next.

The main problem it solves is focus. I work on one project at a time, but the number of open GitHub issues and stray ideas keeps breaking it. The board should make the next thing obvious and hide the rest.

## Goals and non-goals

Goals:

- One place to see every project's open work, with GitHub issues as the source of truth.
- Make the next task obvious and limit how much is in progress at once.
- Start, watch and resume Claude Code sessions per task, from the browser or the terminal.
- Keep Claude Code's real terminal look in the browser.
- Capture new ideas in seconds without leaving the current task.

Non-goals:

- Multi-user, teams, permissions or public hosting.
- Replacing GitHub Issues. The board is a view and a workflow on top of them.
- A general project management tool (sprints, estimates, reports).
- Visual effects for their own sake. Colour is there to make state and priority read at a glance, and fast and functional still comes first.

## Core concepts

| Concept | What it is |
| --- | --- |
| Project | A repo I work on. Linked to a local working directory on the server and optionally to a GitHub repo. Each Project has its own board. |
| Task | One unit of work in a Project. Usually backed by a GitHub issue, but can be local-only. Stays in the same Project for its whole life. |
| Card | How a Task appears on the board: the box showing the Task, its linked issue, its labels and so on. |
| Columns | Now / Next / Later / Done instead of a full kanban. Fixed, not configurable. |
| WIP limit | Now aims for 1 Task and refuses a 3rd, counted across all Projects. Now is shown as a shared strip on every Project's board (ADR-0002). |
| Inbox | One shared holding area for Ideas captured mid-work, each optionally tied to a Project. Not a Column. |
| Idea | Raw text in the Inbox, not yet a Task. Promoted into one or more Tasks, or dropped (ADR-0001). |
| Session | A Claude Code instance tied to a Task, running in its own tmux session. |
| Session state | What a live Session is doing: Working, Needs input or Ready. Reported by Claude Code hooks, gone when the Session ends, separate from the Column. |
| Handoff note | A short "where I left off" summary per Task, so picking work back up takes seconds. |
| Focus view | A screen that shows only the current Task, its session and the next step. |

Vocabulary is defined in [`GLOSSARY.md`](GLOSSARY.md); decisions are in [`docs/adr/`](docs/adr/).

## Key features

- **GitHub issue sync.** Pull open issues per project. Moving or closing a card can update labels or close the issue.
- **WIP limit.** Now refuses a third Task, counted across all Projects. Adding one offers a Swap: pick which Task leaves Now, and it goes to the top of Next in its own Project.
- **Start a session from a card.** One click creates a tmux session in the project directory and runs `claude` with the card's issue as the starting prompt.
- **Live terminal per card.** The card opens the real Claude Code terminal in the browser, full fidelity. I can type into it or open it read-only.
- **Status from hooks.** A Session reads Needs input when Claude asks something and Ready when a turn finishes, and the change is pushed to the board.
- **Quick capture.** One keypress or a single input field drops an Idea into the Inbox, tied by default to the Project you're viewing. Works from the phone too.
- **Auto handoff notes.** When a session stops, Claude writes a two-line summary onto the card.
- **Focus view.** Hides the board and shows only the current card and its terminal.
- **Phone support.** On a narrow screen the board shows Now above one Column at a time. On touch, the Terminal adds a key bar, text selection and swipe scrolling. cdeck can be installed to the home screen.
- **Same sessions everywhere.** A session started from the board can also be attached from the terminal (`tmux attach -t task-42`) over SSH or mosh.

## Potential implementations

The recommended approach mixes A and C: the real terminal is the main view, and hooks drive the board state. B is an option for later automation.

### A. Real terminal in the browser

- Each card's session runs `claude` inside a named tmux session.
- The page embeds **xterm.js**. A WebSocket endpoint spawns `tmux attach -t <task>` in a pty and forwards bytes both ways.
- Read-only viewing uses `tmux attach -r`.
- Quick prototype before building it: `ttyd -W tmux attach -t <task>` (leave out `-W` for read-only).
- Pros: exact Claude Code look, sessions survive browser closes, works alongside the terminal. Cons: the board can't "understand" what is on screen.

### B. Structured output

- `claude -p "<prompt>" --output-format stream-json` sends JSON events (messages, tool calls, results).
- Or use the **Claude Agent SDK** for Python to drive sessions from code.
- Pros: full programmatic control, easy to render a custom view or store transcripts. Cons: the terminal look has to be rebuilt; better suited to headless or batch tasks.

### C. Claude Code hooks for status

- cdeck passes command hooks to each Session at launch with `claude --settings`.
- A hook records the Session state on the Session's own tmux session (ADR-0005).
- cdeck watches tmux and pushes changes to the browser over SSE.
- Same mechanism as the Discord bridge, aimed at the board.

### D. GitHub sync

- Read issues with the GitHub REST/GraphQL API or the `gh` CLI. Cache them locally and refresh on a timer or from webhooks over Tailscale Funnel.
- Write back only small things: labels for column, closing on Done, an optional comment with the handoff note.

## Suggested stack and architecture

A FastAPI backend with a React single-page frontend. Most of the app's work happens in the browser after the page loads: long-lived terminal sockets, drag-and-drop with optimistic moves, many small live updates and keyboard-driven UI. A client-side component model handles that better than server-rendered HTML swaps.

Docker is optional; the app needs direct access to tmux and the project directories, so running it on the host as a systemd service is simpler. In production it is still **one process**: FastAPI serves the built frontend as static files next to the API.

- **Backend:** FastAPI (Python 3.12, managed with `uv`), SQLite via SQLModel, background task for GitHub sync. Exposes a JSON API under `/api`, an SSE stream at `/api/events`, and terminal WebSockets under `/ws`.
- **Frontend:** Vite + React + TypeScript (no Next.js; there is no need for SSR or a second server).
  - **TanStack Query** for server state. SSE events invalidate or patch the relevant queries, so there is no separate client store.
  - **dnd-kit** for the board. Moves are optimistic and roll back if the server refuses them (e.g. the WIP limit).
  - **@xterm/xterm** + fit addon for terminals, wrapped in a `<Terminal taskId>` component that owns its WebSocket lifecycle. It connects when shown and disconnects when left, so switching between the board and Focus view reconnects, and tmux redraws the screen.
  - API types generated from FastAPI's OpenAPI schema with `openapi-typescript`, so the contract stays in sync.
- **Dev setup:** Vite dev server proxies `/api` and `/ws` to FastAPI (`uvicorn --reload`).
- **Sessions:** tmux via `libtmux` or plain subprocess calls; a pty per browser viewer (`ptyprocess` or `asyncio` + `pty`).
- **Integration:** Claude Code hooks writing to tmux, GitHub via API or `gh`.
- **Access:** Tailscale only, minimal auth. The terminal endpoint is effectively a shell, so it must never be exposed publicly.

&#91;embedded content: dashboard architecture · browser, server, sessions\]

The browser only ever talks to the server. The server attaches to each card's tmux session for the terminal, and Claude Code reports back through hooks that write to tmux.

## Suggested build order

1. Board basics: Projects, Tasks, Now/Next/Later/Done, Inbox of Ideas, WIP limit with Swap. Local SQLite with Alembic migrations.
2. GitHub sync: import issues per project, link Tasks to issues.
3. Sessions: start a tmux + `claude` session from a card, list running sessions.
4. Browser terminal: xterm.js over WebSocket attached to the card's tmux session.
5. Hooks: status updates from Claude Code pushed live to the board.
6. Handoff notes and Focus view.
7. Phone support: everything the desktop does, from a phone (#17).

Deferred past the MVP: write-back to GitHub (#92). Headless tasks (#93) became Workflow Agent steps, specified in `docs/workflow-spec.md`.

## Open questions

- Should a Task allow more than one session (e.g. retries, or parallel attempts in git worktrees)?
- ~~Is GitHub sync two-way from day one, or read-only first?~~ Read-only first (ADR-0003, #12).
- Do local-only Tasks ever get promoted to GitHub issues automatically?
- Should the Discord bridge stay as a notification channel alongside the board? Step 5 leaves it alone (#15); see also #70.
- How are finished sessions archived: keep the tmux session, save a transcript, or both?
- How much of Matt Pocock's skills workflow should map onto Task templates or starting prompts?
