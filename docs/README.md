# cdeck documentation

How cdeck behaves and how it works, written for Agents and contributors, edge cases included.
For what it is and how to get started, see the [README](../README.md).

The public docs, for people who use cdeck, are a site of their own in [`website/`](../website/), published at <https://razorblade23.github.io/cdeck/> ([ADR-0069](adr/0069-the-public-docs-are-written-apart-from-docs.md)).
The app links to it with **Documentation** at the head of the Settings page; the address is in `frontend/src/docsSite.ts`.
Preview them with `cd website && npm ci && npm run dev` (or `make site`).
Build them with `npm run build` (or `make site-build`), which also fails on a broken internal link.
The field tables of the Step pages come from `backend/src/cdeck/workflows/schema.json`.

`make site-media` makes every still and video of the site into `website/src/assets/`, to be committed; `make site-media ONLY=steps/gate` remakes one shot, or all below a folder.
It builds the frontend and runs a throwaway cdeck (`scripts/preview.sh`) with the invented Pantry sample Project and a stand-in Agent, so it never touches your cdeck and runs no `claude` or `codex`.
It needs `uv sync` in `backend`, `npm ci` in `frontend`, Node 22.13 or newer, ffmpeg with libx264, and Chromium. CI doesn't run it.
A shot is one file below `website/media/shots/`, named as its picture is: `shots/steps/gate.mjs` makes `assets/steps/gate.png`.
It gives the `page`, what must be on it before the picture (`ready`), and as needed a `viewport` (`desktop` or `phone`), a `size`, an element to `clip` to and `actions` (`click`, `type`, `wait`, `scroll`, `pause`).
With `video: true` the actions are recorded, and one of them, `{ still: true }`, takes the still shown to readers who turn motion off.
A video lasts 5 to 15 seconds and is at most 1 MB, or the command fails.
Videos are made after the stills, one at a time, so a video that changes something should use a Task no other video needs.
The sample is in `website/media/seed.mjs` and `website/media/pantry/`; the Gate page shows `pantry/workflows/plan-first.yaml` from there.

A shot can name another sample than Pantry's own with `sample`, a file in `website/media/samples/` that exports `seed`.
Each sample gets a cdeck of its own, so that what one adds to the Board shows in no other's pictures; `setUp` in `seed.mjs` gives it the Project to begin with.
How many Tasks its Now holds is set in `website/media/make.sh`.
The samples `sessions`, `parallel` and `one-session` have live Sessions, whose Terminals replay recordings of real ones (`website/media/recordings/`), so making the pictures needs no login.
A shot of theirs puts a Session at a moment with `replay: { task, to }`, where `to` is a second of the recording, `end`, or a Session state; as an action of a video, with a `speed` too, it plays there.
A recording has a width and a height of its own: the command prints the size of the open Terminal beside each still, and a shot's `size` should give it the 130 × 38 they were recorded at, or 43 × 44 on a phone.

Record them again only when Claude Code looks different or the scenes change, as it runs the real `claude` with your login and uses some of your plan:

1. `sh website/media/record.sh DIRECTORY`, with a directory outside the repository. `SCENES='cook-times run'` records only those; the scenes are in `record.mjs`, their Tasks in `samples/sessions.mjs`. It takes about two minutes, and runs no Agent unless `cdeck` in a Session reaches the throwaway cdeck. A Session that asks for something its scene doesn't expect is said to end `needs_input`: record that scene again.
2. `python3 website/media/scrub.py DIRECTORY NAME ORGANISATION`, with the words of your Claude account. It takes the paths and the plan out, looks for anything personal on every screen and in the file, and writes `recordings/` only for those without.
3. `make site-media ONLY=sessions`, and look at the pictures.

Docs are written one sentence to a line, so that two edits to one paragraph seldom conflict.
[Using Workflows](workflows/using.md) and the [Workflow spec](workflows/spec.md) already are; the others are not yet.

## Running it

- [Setup](setup.md): requirements and checking the Sandbox, the settings reference, allowed hosts, Tailscale, systemd and security.

## Using it

- [Desk](desk.md): what needs you, across all Projects, where cdeck opens.
- [Board](board.md): project colours, layout, the Blocked view and live updates.
- [Phone](phone.md): the phone layout, touch and installing.
- [Focus view](focus-view.md)
- [Comments](comments.md): the timeline of a Task: its Notes, kept in cdeck, and its GitHub Issue's Comments.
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
- [Example Workflows](workflows/README.md): one per way of working a Task, and a local Triage.
- [Workflow spec](workflows/spec.md): the file format, Runs and Agent steps.
- [Assessments and Tracks](workflows/tracks.md): what Triage says a Task is, and which Workflow each Project's rules run for it.
- [Run children](workflows/run-children.md): carry out a Parent Task's `ready-for-agent` Child Tasks in blocker order after one confirmation.
- [Breaking down big Tasks](workflows/breakdown.md): from a Task to one combined branch, through a spec, Child Tasks and Child Runs.

## Developing it

- [Step kinds](step-kinds.md): how a Run reaches the code of a Step, and what adding a Step kind takes.
- [Testing](testing.md): fast and heavy tests, the lock on heavy runs, who runs what, and the weekly coverage report.
- [Coding standards](../CODING_STANDARDS.md): what a change must meet before it is done, and what a review checks.
- [Working beside other Agents](agents/parallel-work.md): previews, API types, migration and ADR numbers, and merges, with several worktrees and a live cdeck on one machine.

## Design

- [UI patterns](ui-patterns.md): where a feature belongs, phone and desktop, states, dialogs, wording, a checklist for designing a feature, and the known gaps.
- [Design system](../DESIGN.md): colours, type, layout, depth and components.
- [Glossary](../GLOSSARY.md): the project's terms.
- [Architecture decision records](adr/)
- [Agent conventions](agents/): the issue tracker, triage labels and domain docs.

## Research

- [Local models for triage](research/local-triage.md): whether a model in Ollama on the dev server can triage a Task (#384).
