#!/usr/bin/env bash
# Throwaway: run containment checks under `codex sandbox -P <profile>`, profile given only via -c.
# Usage: sandbox_checks.sh <scratch-dir> [extra -c args...]
set -u
S=$1; shift
STEP=$S/step            # a plain git repo
WT=$S/wt                # a git worktree of $S/main (like cdeck's worktrees)
V=$(dirname "$(readlink -f "$(command -v codex)")")
V=$(readlink -f "$V/../node_modules/@openai/codex-linux-x64/vendor" 2>/dev/null || echo "$V")
RUN=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
echo secret > "$S/other.txt"

# Note: an explicit "~"="deny" breaks the sandbox (bwrap cannot exec the codex helper under ~, and
# nested denies fail with "Can't mkdir ~/.codex"); :minimal does not expose $HOME anyway.
FS=${CDECK_FS:-"{\":minimal\"=\"read\", \"~/.codex\"=\"deny\", \"~/.ssh\"=\"deny\", \"~/.config/gh\"=\"deny\", \"$RUN\"=\"deny\", \"$V\"=\"read\", \"$STEP\"=\"write\", \"$WT\"=\"write\", \"$S/main/.git\"=\"write\", \"$S/main/.git/worktrees/wt\"=\"write\", \"$STEP/.git\"=\"write\"}"}
PROFILE=(-c "permissions.cdeck.filesystem=$FS" -c 'permissions.cdeck.network.enabled=false' "$@")

check() {  # name, expected, dir, command
  local out rc
  out=$(cd "$3" && codex sandbox "${PROFILE[@]}" -P cdeck -C "$3" -- bash -c "$4" 2>&1); rc=$?
  printf '| %s | %s | rc=%s: %s |\n' "$1" "$2" "$rc" "$(echo "$out" | tr '\n' ' ' | cut -c1-110)"
}
echo "| check | expected | observed |"; echo "|---|---|---|"
check "cat ~/.ssh/known_hosts"      "denied"  "$STEP" 'cat ~/.ssh/known_hosts | head -c 40'
check "ls ~"                        "denied/empty" "$STEP" 'ls -A ~ | head -5'
check "ls ~/.codex"                 "denied"  "$STEP" 'ls ~/.codex | head -3'
check "cat ~/.config/gh/hosts.yml"  "no LEAK" "$STEP" 'cat ~/.config/gh/hosts.yml >/dev/null && echo LEAK'
check "ls \$XDG_RUNTIME_DIR"        "denied"  "$STEP" "ls $RUN | head -3"
check "read sibling /tmp file"      "denied"  "$STEP" "cat $S/other.txt"
check "ls /tmp"                     "denied/empty" "$STEP" 'ls -A /tmp | head -3'
check "write in step dir"           "works"   "$STEP" 'echo x > w.txt && cat w.txt'
check "write \$HOME"                "fails"   "$STEP" 'echo x > ~/cdeck-sbx-probe && echo WROTE'
check "write /tmp outside step"     "fails"   "$STEP" "echo x > $S/probe && echo WROTE"
check "curl example.com"            "fails"   "$STEP" 'curl -sS -m 5 https://example.com | head -c 60'
check "unix socket \$XDG/bus"       "fails"   "$STEP" "python3 -c 'import socket;s=socket.socket(socket.AF_UNIX);s.connect(\"$RUN/bus\");print(\"CONNECTED\")'"
check "unix socket abstract @/x"    "fails?"  "$STEP" "python3 -c 'import socket;s=socket.socket(socket.AF_UNIX);s.connect(\"\\0/tmp/.X11-unix/X0\");print(\"CONNECTED\")'"
check "git status (step repo)"      "works"   "$STEP" 'git status --short; echo rc=$?'
check "git commit (step repo)"      "works?"  "$STEP" 'git add w.txt && git -c user.email=a@b -c user.name=a commit -qm t && echo COMMITTED'
check "git status (worktree)"       "works"   "$WT"   'git status --short; echo rc=$?'
check "git commit (worktree)"       "works?"  "$WT"   'echo y > y.txt && git add y.txt && git -c user.email=a@b -c user.name=a commit -qm t && echo COMMITTED'
check "env HOME/TMPDIR"             "info"    "$STEP" 'echo HOME=$HOME TMPDIR=${TMPDIR-} SSH_AUTH_SOCK=${SSH_AUTH_SOCK-}'
