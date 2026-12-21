# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Solo developers who self-host their own copy of cdeck on their dev machine: the author first, and any other developer running it for themselves. Design for someone who isn't the author. Each copy has exactly one user; there are no teams, roles or logins.

The user juggles several Projects at once and hands much of the work to coding Agents (Claude Code, or Codex). Their job in cdeck is to stay focused: see the next Task, keep work in progress small, and notice at once when an Agent is waiting on them, then Answer, steer or review.

They use it **phone first**: much of the time cdeck is glanced at and answered from a phone, reached over Tailscale and installed to the home screen. Longer planning and terminal work happens at a desk. When phone and desktop pull against each other, the phone wins.

## Product Purpose

A self-hosted personal kanban board with a coding Agent behind each Task. It lets one person run several Projects and several Agents at once without losing track of what needs them.

Success: the user always knows what needs them right now, answers it in seconds from wherever they are, and gets back to their own work. Nothing waiting on them goes unnoticed.

## Positioning

cdeck runs on the user's own machine, next to their repos, tmux and the real Claude Code or Codex sessions. A task tracker or hosted agent service cannot honestly claim this: the browser terminal is the actual session, each Task gets its own git worktree, and Workflows run Agent steps that only the user can approve. It owns the work on the user's machine, with GitHub Issues as an intake: they come in by Sync, and a Task may be Published as one.

## Operating Context

- Home is the **Desk** (`/`): across all Projects, what Needs you (Gates, Asking Runs, failed Runs, Sessions waiting on you), what is In progress and what is To review. The **Board** (`/board`) holds Now, Next, Later and Done for each Project.
- Layout follows width: one pane with bottom tabs at 600 px or less; Desk | Run at 601 to 1199 px; Desk | Run | Evidence at 1200 px or more.
- Used alongside GitHub Issues and draft Pull requests, tmux, git worktrees, and web push Notifications.
- Terms are fixed and defined in `GLOSSARY.md` (Project, Task, Card, Column, WIP limit, Session, Run, Gate, Track, Workflow, Idea and others). UI copy uses them and avoids the listed alternatives.

## Capabilities and Constraints

- Board with a WIP limit across all Projects (Now aims for one fewer than its cap, 2 by default and set by `CDECK_WIP_LIMIT`, and refuses more than the cap); one-way GitHub Issue Sync; Ideas kept apart from Tasks.
- Start, stop and resume a Claude Code or Codex Session per Task; the real terminal in the browser, with image and file uploads and a read-only mode.
- Workflows of Agent steps, with Gates and Asking Runs that only the user answers, Child Runs, Tracks, and a Run page shown as a vertical timeline.
- Handoff notes, a Focus view, web push Notifications, an installable phone layout, and Desk keyboard shortcuts on desktop.
- Stack: FastAPI, SQLModel and SQLite backend; Vite, React and TypeScript with TanStack Query frontend, served by FastAPI as one process.
- No login. The terminal is effectively a shell on the machine, so cdeck binds to localhost or a Tailscale address only and is never public.
- Not for teams, not a general project management tool (no sprints, estimates or reports), not a hosted tracker: GitHub Issues are an intake, and cdeck owns the work.

## Brand Commitments

- The name is **cdeck**, written in lowercase.
- Voice: plain, short and literal, as in `docs/` and `GLOSSARY.md`. Glossary terms are capitalised (a Task, a Run, a Gate).
- Existing assets: `frontend/public/favicon.svg` and the app icons (`icon-192.png`, `icon-512.png`, `icon-maskable-512.png`) in `frontend/public/`.

## Evidence on Hand

- Product behaviour is documented in `docs/` (indexed by `docs/README.md`), decisions in `docs/adr/`, terms in `GLOSSARY.md`.
- There are no testimonials, user counts, benchmarks or press. Do not invent any.

## Product Principles

1. What needs you comes first. Gates, questions and waiting Sessions are never hidden behind a badge or a second tap.
2. Phone first. Every action that needs the user must work well one-handed on a phone.
3. Focus over capacity. Fewer things in progress, and the next one obvious.
4. The user stays in charge. Agents propose; only the user approves a Run, answers a Gate, opens a Pull request or merges one, or allows a Run to merge by itself.
5. One tool, one user, one machine. No team features, no public hosting.

## Accessibility & Inclusion

WCAG 2.2 AA. No other specific needs established.
