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
- Polished UI for its own sake. Fast and functional comes first.

## Core concepts

| Concept | What it is |
| --- | --- |
| Project | A repo I work on. Linked to a GitHub repo and a local working directory on the server. |
| Card | One unit of work. Usually backed by a GitHub issue, but can be local-only. |
| Columns | Now / Next / Later / Done instead of a full kanban. Now holds 1 card, 2 at most, enforced in code. |
| Inbox | A holding area for ideas captured mid-task. Sorted later into a project and a column, or dropped. |
| Session | A Claude Code instance tied to a card, running in its own tmux session (e.g. `task-42`). |
| Card state | Derived from the session: idle, running, needs input, done. Updated by Claude Code hooks. |
| Handoff note | A short "where I left off" summary per card, so picking work back up takes seconds. |
| Focus view | A screen that shows only the current card, its session and the next step. |

## Key features

- **GitHub issue sync.** Pull open issues per project. Moving or closing a card can update labels or close the issue.
- **WIP limit.** The Now column refuses a third card. Adding one means consciously swapping something out.
- **Start a session from a card.** One click creates a tmux session in the project directory and runs `claude` with the card's issue as the starting prompt.
- **Live terminal per card.** The card opens the real Claude Code terminal in the browser, full fidelity. I can type into it or open it read-only.
- **Status from hooks.** Cards move to "needs input" when Claude asks something and to "done" when a run finishes, with no polling.
- **Quick capture.** One keypress or a single input field drops a thought into the Inbox. Works from the phone too.
- **Auto handoff notes.** When a session stops, Claude writes a two-line summary onto the card.
- **Focus view.** Hides the board and shows only the current card and its terminal.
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

- Configure hooks (`SessionStart`, `Notification`, `Stop`, optionally `PreToolUse`/`PostToolUse`) to call the dashboard API with the task id.
- The task id can be passed through an environment variable set when the session is spawned.
- The board pushes changes to the browser over SSE or a WebSocket.
- Same mechanism as the Discord bridge, aimed at the board.

### D. GitHub sync

- Read issues with the GitHub REST/GraphQL API or the `gh` CLI. Cache them locally and refresh on a timer or from webhooks over Tailscale Funnel.
- Write back only small things: labels for column, closing on Done, an optional comment with the handoff note.

## Suggested stack and architecture

A FastAPI backend with a React single-page frontend. Most of the app's work happens in the browser after the page loads: long-lived terminal sockets, drag-and-drop with optimistic moves, many small live updates and keyboard-driven UI. A client-side component model handles that better than server-rendered HTML swaps.

Docker is optional; the app needs direct access to tmux and the project directories, so running it on the host as a systemd service is simpler. In production it is still **one process**: FastAPI serves the built frontend as static files next to the API.

- **Backend:** FastAPI (Python 3.12, managed with `uv`), SQLite via SQLModel, background task for GitHub sync. Exposes a JSON API under `/api`, an SSE stream at `/api/events`, terminal WebSockets under `/ws`, and hook endpoints under `/hooks`.
- **Frontend:** Vite + React + TypeScript (no Next.js; there is no need for SSR or a second server).
  - **TanStack Query** for server state. SSE events invalidate or patch the relevant queries, so there is no separate client store.
  - **dnd-kit** for the board. Moves are optimistic and roll back if the server refuses them (e.g. the WIP limit).
  - **@xterm/xterm** + fit addon for terminals, wrapped in a `<Terminal taskId>` component that owns its WebSocket lifecycle and stays mounted when switching between the board and Focus view.
  - API types generated from FastAPI's OpenAPI schema with `openapi-typescript`, so the contract stays in sync.
- **Dev setup:** Vite dev server proxies `/api`, `/ws` and `/hooks` to FastAPI (`uvicorn --reload`).
- **Sessions:** tmux via `libtmux` or plain subprocess calls; a pty per browser viewer (`ptyprocess` or `asyncio` + `pty`).
- **Integration:** Claude Code hooks posting to `/hooks/<event>`, GitHub via API or `gh`.
- **Access:** Tailscale only, minimal auth. The terminal endpoint is effectively a shell, so it must never be exposed publicly.

&#91;embedded content: dashboard architecture · browser, server, sessions\]

The browser only ever talks to the server. The server attaches to each card's tmux session for the terminal, and Claude Code reports back through hooks.

## Suggested build order

1. Board basics: projects, cards, Now/Next/Later/Done, Inbox, WIP limit. Local SQLite only.
2. GitHub sync: import issues per project, link cards to issues.
3. Sessions: start a tmux + `claude` session from a card, list running sessions.
4. Browser terminal: xterm.js over WebSocket attached to the card's tmux session.
5. Hooks: status updates from Claude Code pushed live to the board.
6. Handoff notes and Focus view.
7. Nice-to-haves: write-back to GitHub, mobile-friendly capture, stream-json/Agent SDK for headless tasks.

## Open questions

- Should a card allow more than one session (e.g. retries, or parallel attempts in git worktrees)?
- Is GitHub sync two-way from day one, or read-only first?
- Do local-only cards ever get promoted to GitHub issues automatically?
- Should the Discord bridge stay as a notification channel alongside the board?
- How are finished sessions archived: keep the tmux session, save a transcript, or both?
- How much of Matt Pocock's skills workflow should map onto card templates or starting prompts?
