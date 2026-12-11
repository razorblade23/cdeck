#!/usr/bin/env bash
# Throwaway hook: append stdin JSON + pane env to $HOOK_LOG (default: $1).
LOG=${1:?log path}
python3 -c '
import json, os, sys, time
raw = sys.stdin.read()
try: payload = json.loads(raw)
except Exception: payload = {"_raw": raw}
rec = {"t": round(time.time(), 3), "ppid": os.getppid(), "cwd_proc": os.getcwd(),
       "TMUX": os.environ.get("TMUX"), "TMUX_PANE": os.environ.get("TMUX_PANE"),
       "CDECK_MARK": os.environ.get("CDECK_MARK"),
       "codex_env": sorted(k for k in os.environ if k.startswith("CODEX")),
       "payload": payload}
open(sys.argv[1], "a").write(json.dumps(rec) + "\n")
' "$LOG"
exit 0
