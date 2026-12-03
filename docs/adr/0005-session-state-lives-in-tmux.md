# Session state lives in tmux

Claude Code hooks, passed to each Session at launch, run a command that records the Session state on the Agent's tmux pane, so that it goes with the pane wherever the user moves it. cdeck watches tmux and pushes changes to the browser. So tmux stays the only source of truth about Sessions: state survives a restart of cdeck, including changes made while it was down, and vanishes with the Session. There is no endpoint for hooks, no database column for state and no access rule for callers that are not the browser. The price is that cdeck has to check tmux about once a second.

## Considered Options

- **HTTP hooks into cdeck** (as first written in `project_plan.md`): updates arrive instantly, but reports are lost while cdeck is down, the state needs a home in memory or the database that must be reconciled with tmux, and `SessionStart` cannot be an HTTP hook, so a command is needed anyway.
