# GitHub Sync is one-way and acts only on Issue state changes

Sync reads from GitHub and writes nothing back. It overwrites a Linked Task's title and body, but it touches the Task's Column only when the Issue changes between open and closed: closed as completed moves the Task to Done, closed as not planned or duplicate removes it (ADR-0036 moves it to Done with `wontfix` instead), and reopening brings it back to the bottom of Later. So the board and GitHub are allowed to disagree. A Task you moved to Done stays there while its Issue is open, and that is intended, not a bug. We rejected reconciling the Column with the Issue's state on every Sync, because without write-back it would keep undoing your own moves.

ADR-0010 later lets a Workflow's Issue step label and comment on an Issue. Sync itself still writes nothing, and moving a Card writes nothing to GitHub.

## Considered Options

- **Reconcile on every Sync** (an open Issue is never in Done, a closed one always is): the board always matches GitHub, but local moves don't stick.
- **Two-way from the start**: removes most disagreement, but adds write permissions, conflict handling and failure cases before reading has proved itself. Write-back was left for a later build step, and has since been turned down: see ADR-0036 and [`.out-of-scope/github-write-back.md`](../../.out-of-scope/github-write-back.md).
