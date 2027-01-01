# cdeck documentation

How cdeck behaves and how it works, written for Agents and contributors, edge cases included.
For what it is and how to get started, see the [README](../README.md).

The public docs, for people who use cdeck, are a site of their own in [`website/`](../website/), published at <https://razorblade23.github.io/cdeck/> ([ADR-0069](adr/0069-the-public-docs-are-written-apart-from-docs.md)).
[The public docs](website.md) says how they are built, how their pictures are made and what keeps them right.

Docs are written one sentence to a line, so that two edits to one paragraph seldom conflict.
[Using Workflows](workflows/using.md) and the [Workflow spec](workflows/spec.md) already are; the others are not yet.

## Running it

- [Setup](setup.md): requirements and checking the Sandbox, the settings reference, allowed hosts, Tailscale, systemd and security.

## Using it

- [Desk](desk.md): what needs you, across all Projects, where cdeck opens.
- [Board](board.md): project colours, layout, the Blocked view and live updates.
- [Phone](phone.md): the phone layout, touch and installing.
- [Focus view](focus-view.md)
- [Comments](comments.md): the timeline of a Task: its Notes, kept in cdeck, with their Categories and Superseded marks, and its GitHub Issue's Comments.
- [Handoff notes](handoff-notes.md)
- [Markdown](markdown.md): where task bodies, comments and notes are rendered, and what is kept raw.
- [Notifications](notifications.md)

## Sessions

- [Sessions](sessions.md): start and resume, Starter skills, session state, context use and plan limits.
- [The `cdeck task` command](task-command.md): how an Agent creates, reads and lists Tasks from a Session and reads a Task's Runs (their Steps, output and Attempt logs) with `cdeck run` and the Workflow files with `cdeck workflow`, how it drafts a Project's Kinds, Areas and Tracks with `cdeck project`, the guide that makes cdeck a repository's issue tracker and the permission rules for it, and how Tasks are exported as Markdown.
- [Terminal](terminal.md): keys, images and files, the key bar, scrolling and several viewers.
- [Parallel Sessions and Worktrees](worktrees.md), with [opening a Pull request](worktrees.md#opening-a-pull-request) and [merging a Task](worktrees.md#merging-a-task).

## Workflows

- [Using Workflows](workflows/using.md): Dispatch, the Run page, Gates, Asking, the Workflows page, Triggers and Plan limits.
- [Example Workflows](workflows/README.md): one per way of working a Task, and a local Triage, with how a copy of yours is [brought up to date](workflows/README.md#updating-a-copy-of-yours).
- [Codex as the main reviewer](workflows/codex-review.md): the block to paste into `small`, `trivial` or `breakdown`.
- [Workflow spec](workflows/spec.md): the file format, Runs and Agent steps.
- [Assessments and Tracks](workflows/tracks.md): what Triage says a Task is, and which Workflow each Project's rules run for it.
- [Run children](workflows/run-children.md): carry out a Parent Task's `ready-for-agent` Child Tasks in blocker order after one confirmation.
- [Breaking down big Tasks](workflows/breakdown.md): from a Task to one combined branch, through a spec, Child Tasks and Child Runs.

## Developing it

- [Step kinds](step-kinds.md): how a Run reaches the code of a Step, and what adding a Step kind takes.
- [Testing](testing.md): fast and heavy tests, the lock on heavy runs, who runs what, the weekly coverage report, the changelog, and how to make a release.
- [Coding standards](../CODING_STANDARDS.md): what a change must meet before it is done, and what a review checks.
- [The public docs](website.md): previewing and building the site in `website/`, its pictures and videos, and the recorded Sessions.
- [One Pull request for a big piece of work](agents/big-work.md): the shared branch that collects decisions and code, stacked Pull requests, and what the changelog gets.
- [Working beside other Agents](agents/parallel-work.md): previews, API types, migration and ADR numbers, and merges, with several worktrees and a live cdeck on one machine.

## Design

- [UI patterns](ui-patterns.md): where a feature belongs, phone and desktop, states, dialogs, wording, a checklist for designing a feature, and the known gaps.
- [Design system](../DESIGN.md): colours, type, layout, depth and components.
- [Glossary](../GLOSSARY.md): the project's terms.
- [Architecture decision records](adr/)
- [Agent conventions](agents/): the issue tracker, triage labels and domain docs.

## Research

- [Local models for triage](research/local-triage.md): whether a model in Ollama on the dev server can triage a Task (#384).
