# Sessions follow the focus rules to start, then outlive board moves

Start and Resume move the Task into Now, so opening a Session goes through the WIP limit and, when Now is full, a Swap. After that the Session and the Column are independent: moving the Task out of Now leaves Claude Code running. A Project has at most one Session at a time, because all its Tasks share one working directory and two runs could overwrite each other's edits or switch branches under each other. Sync never stops a Session: a background job should not kill work in progress, so a Task that Sync would remove stays until its Session ends. This qualifies ADR-0003, where an Issue closed as not planned or duplicate removes the Task.

ADR-0012 keeps Workflow Runs outside these rules: only Sessions, which you attend, go through the WIP limit.

## Considered Options

- **Sessions ignore Columns**: simpler, but Claude could run on five Later Tasks while Now claims one thing has your focus.
- **A git worktree per Session**: allows parallel Sessions in a Project, but brings branch naming, cleanup and non-git directories with it. Deferred to #36.
- **Sync stops the Session**: keeps the board matching GitHub, but an Issue often closes while Claude is still working, for example when its own pull request is merged.
