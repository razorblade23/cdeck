# cdeck owns one Worktree per Task

A Project with Parallel Sessions on gives each Task its own Worktree, which lifts ADR-0004's limit of one Session per Project for it. cdeck creates and removes these with git, in its data directory, and runs `claude` inside them. A Worktree belongs to the Task, not to a Session, so Stop and Resume return to the same files. The switch is off by default and only for git repositories, because a fresh checkout lacks untracked files and some repositories will not work in one.

cdeck never discards work on its own. It removes a Worktree when its Task is Done or deleted, but keeps one holding uncommitted or untracked files, or commits on no branch, until you confirm, and it never deletes a branch.

## Considered Options

- **Claude Code's `--worktree`**: far less to build, but its cleanup is made for someone at the keyboard. It can remove a clean worktree and its branch on exit or stop to prompt, and using it with `--session-id` is undocumented.
- **A Worktree only for a second Session in a busy Project**: keeps the main checkout for the usual case, but where a Task's code is would depend on the order Sessions were opened.
- **A Worktree per Session**: nothing carries over between Sessions, but uncommitted work is stranded at every Stop and a resumed conversation no longer matches its files.
- **Inside the repository (`.claude/worktrees/`)**: Claude Code's own place, but it needs an ignore rule, shows up in searches of the main checkout and mixes with the worktrees Claude Code manages.
