# CLAUDE.md

## cdeck serves many Projects

cdeck is meant to be used for multiple Projects, and this repository is only one of them. A fix or feature in cdeck SHOULD NOT solve something for cdeck's own repository alone: it must work for any other Project too, including future ones.

- Assume nothing about a Project that is true only of this repository: its directories (`backend`, `frontend`), its tools (`uv`, `ruff`, `npm`), its name or its documents. This goes for the code, and for the Workflows, prompts and skills cdeck ships.
- When a problem shows up in one Project, find the general cause and fix that. What really differs between Projects is for each Project to set, not for cdeck to hard-code.
- Test it with a Project that isn't laid out like this repository.

## Shell

The shell is zsh. Arrays are indexed from 1, not 0.

## Documentation

`README.md` is for people: what cdeck is, how to run it and how to develop it. How it behaves and works belongs in the topic files under `docs/`, indexed by `docs/README.md`. A change in behaviour updates `docs/`; `README.md` changes only when features, setup or commands do.

The public docs for people are in `website/`. A change that a user would notice updates its page there in the same Pull request, written with the skill `writing-public-docs`. Edge cases stay in `docs/` (ADR-0069).

## User interface

Before designing or changing anything in the interface, read `docs/ui-patterns.md` (where a feature belongs, phone and desktop, dialogs, wording, the feature checklist) and `DESIGN.md` (colours, type, components). A change to a rule or a shared component updates them in the same Pull request.

## Agent skills

### Issue tracker

Issues and specs live in cdeck as Tasks, managed with the `cdeck task` command. GitHub Issues are only an intake. See `docs/agents/issue-tracker.md`.

### Big work

A feature and the decisions behind it (ADRs, Glossary terms, specs) reach `main` in one Pull request, titled by what it adds. Never open a Pull request to `main` for a decision whose feature is still to be built. Before you work on a `/wayfinder` map or ticket, a spec, or a Parent or Child Task, read `docs/agents/big-work.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### Parallel work

Other Agents and the user's live cdeck share this machine. Before you run cdeck by hand, look at a page, regenerate the API types, add a migration or an ADR, or merge a branch, read `docs/agents/parallel-work.md`.

## Subagents

Project subagents live in `.claude/agents/`. The main session orchestrates: it owns design decisions and talks to the user. Delegate the work below rather than doing it inline, except where a row says otherwise.

| Agent | Model | Use it for |
| --- | --- | --- |
| `researcher` | Sonnet | One focused question answered from primary sources (docs for the locked version, changelogs, this codebase, GitHub issues) before a design decision. Read-only. |
| `issue-writer` | Sonnet | Breaking a spec or design summary into many cdeck Tasks: vertical slices, acceptance criteria, triage label, parent/blocking links. Say "draft" or "create" explicitly. For up to three Tasks whose content is already in your context, run `cdeck task create`, `note` and `block` yourself (`docs/task-command.md`) instead. |
| `diagnoser` | Opus | A bug whose cause isn't proven yet: it reproduces it with a failing test and returns the cause. It never fixes. |
| `implementer` | Sonnet | Code and tests for one settled slice (a Task number or precise spec), plus running the tests it affects, never the full suite. Leaves changes uncommitted unless told otherwise. |
| `test-runner` | Haiku | Any test, lint or build run whose full output the orchestrator doesn't need. Give it test IDs, changed files or a suite name; it returns only failures. |

Typical flow: `researcher` (if facts are missing) → decide with the user → `issue-writer` (or `cdeck task` directly for up to three) → `implementer` per Task → `test-runner` for re-runs → the skill `mattpocock-skills:code-review` → full backend suite and the browser tests once, through `test-runner` → one Pull request, decisions included (`docs/agents/big-work.md`).

For a bug: `diagnoser` → `implementer`, given the diagnosis and the failing test → the same review and full suite. If the bug can't be reproduced, ask the user before anything is fixed.

- Design questions never go to `implementer` or `issue-writer`. If either reports one back, resolve it with the user, then re-delegate.
- The full backend suite (`uv run pytest --full`; see `docs/testing.md`) and the browser tests (`npm run test:browser` in `frontend/`) run once per branch, when all slices are in and before the Pull request, started by the main session. Never ask an `implementer` for the backend one; it runs only the browser test files its change touches. Never run two test runs at once. A test that fails there is run again alone, not with the whole suite.
- A review here is the two-axis `mattpocock-skills:code-review`, not Claude Code's built-in `code-review`, which checks no spec. Its Standards subagent runs on Sonnet and its Spec subagent on Opus.
- Give each subagent a self-contained prompt: Task number or spec, relevant files, and what "done" means. They don't see this conversation.
- An Agent step of a Workflow can't use these subagents. A rule that both must follow belongs in `docs/` (such as `docs/testing.md`), linked from here, not only in a subagent's file.
