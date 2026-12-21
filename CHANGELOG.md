# Changelog

What changed in cdeck, newest first. Each merged Pull request adds its title under **Unreleased** by itself, through [`.github/workflows/changelog.yml`](.github/workflows/changelog.yml); a Pull request labelled `skip-changelog` is left out. A release renames **Unreleased** to its version and date and starts a new, empty **Unreleased** above it.

## Unreleased

- stepFields.test.ts fails on the Repeat step of breakdown.yaml ([#636](https://github.com/razorblade23/cdeck/pull/636))
- Prepare cdeck for open sourcing ([#635](https://github.com/razorblade23/cdeck/pull/635))

## 0.1.0 - 2026-12-21

The first public release. What cdeck could do by then:

- A board per Project (Now, Next, Later, Done) with a limit on Now, a Blocked view, Ideas, and Tasks synced from GitHub Issues with their Comments.
- The Desk: every Session and Run that is waiting for you, across all Projects.
- A Claude Code or Codex Session behind each Task, in tmux, with the terminal in the browser, image and file uploads, a chosen model, Handoff notes and Notifications.
- Parallel Sessions, each Task in its own git Worktree, with draft Pull requests and merging from cdeck.
- Workflows: YAML pipelines of Agent, Model, Gate, Task, Issue, Combine and Merge steps, version 2 files with Guards and Repeat steps, edited in the browser as a Step tree.
- Every program of a Run in one Sandbox (`srt` with bubblewrap), with Grants for domains, read paths, Unix sockets and MCP servers.
- Triage that assesses a Task's Kind, Effort and Areas, and Tracks that route it to a Workflow; Run Next, Run children and breaking down big Tasks into Child Runs that are combined into one branch.
- Model steps on a local Backend such as Ollama, with a fall-back to Claude, and Activity lines.
- `cdeck task`, `cdeck run` and `cdeck workflow`: cdeck as the issue tracker of a repository's Agents.
- A phone layout, installable to the home screen, and daily database backups.
