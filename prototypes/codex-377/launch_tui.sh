#!/usr/bin/env bash
# Throwaway: launch the Codex TUI with logging hooks passed purely via -c.
# Usage: launch_tui.sh <hook-log> [extra codex args...]   (run inside a tmux pane)
LOG=$1; shift
mapfile -t HC < <("$(dirname "$(readlink -f "$0")")/hooks_config.sh" "$LOG")
export CDECK_MARK=pane-env-visible
exec codex -m gpt-6-luna -c model_reasoning_effort='"low"' --dangerously-bypass-hook-trust "${HC[@]}" "$@"
