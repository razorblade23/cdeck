#!/usr/bin/env bash
# Throwaway: print -c args (one per line) that register hook_log.sh for the given events.
LOG=$1; shift
HOOK=$(dirname "$(readlink -f "$0")")/hook_log.sh
for ev in ${@:-SessionStart UserPromptSubmit PreToolUse PermissionRequest PostToolUse Stop SessionEnd}; do
  printf -- '-c\nhooks.%s=[{hooks=[{type="command",command="%s %s",timeout=10}]}]\n' "$ev" "$HOOK" "$LOG"
done
