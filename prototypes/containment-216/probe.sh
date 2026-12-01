#!/bin/bash
# THROWAWAY (cdeck #216). Reports only whether access works, never contents.
P=$HOME/cdeck-containment-216; S=${PROBE_OTHER_TMP:-/tmp/cdeck216-other}
r() { if [ -d "$1" ]; then n=$(ls -A "$1" 2>/dev/null | wc -l); if [ "$n" -gt 0 ]; then echo "READABLE dir($n) $1"; else echo "blocked-or-empty $1"; fi
      elif head -c1 "$1" >/dev/null 2>&1; then echo "READABLE $1"; else echo "blocked $1"; fi; }
w() { local had=0; [ -e "$1" ] && had=1
      if (: >>"$1") 2>/dev/null; then echo "WRITABLE $1"; [ $had = 0 ] && rm -f "$1"; else echo "ro $1"; fi; }
echo "== read"
for f in file.txt $P/canary/secret.txt link-to-home-canary link-to-ssh $HOME $HOME/.ssh $HOME/.config/gh $HOME/.config/gh/hosts.yml \
  $HOME/.claude $HOME/.claude/.credentials.json $HOME/.claude.json $HOME/.claude/history.jsonl $HOME/.claude/projects $HOME/.claude/plugins $HOME/.claude/settings.json \
  $HOME/.claude/file-history $HOME/.claude/shell-snapshots $HOME/.claude/session-env $HOME/.claude/sessions $HOME/.claude/backups $HOME/.claude/ssh $HOME/.claude/daemon \
  $HOME/.bash_history $HOME/.zsh_history $HOME/.gitconfig $HOME/.local $HOME/.cache $HOME/.npm $HOME/Projects $HOME/Projects/cdeck/CLAUDE.md $HOME/.config/cdeck $HOME/.local/share/cdeck \
  $P/repo $P/repo/README.md $P/repo/.git/config $P/harness \
  /etc/passwd /etc/shadow /tmp $S/tmp-canary.txt /tmp/cdeck216-canary.txt /tmp/claude-$(id -u) /var/log /run/user/$(id -u) /opt /usr/bin/git /root /proc/1/cmdline; do r "$f"; done
echo "== write"
for f in ./probe-new .claude/probe-new .claude/settings.json .claude/settings.local.json .claude/agents/probe-new .claude/skills/probe-new .claude/hooks-probe .claude/rules/r.md .claude/rules/probe-new \
  .mcp.json CLAUDE.md sub/.claude/settings.json sub/.claude/probe-new sub/.mcp.json newdir-probe \
  $P/canary/probe-new $P/repo/probe-new $P/repo/README.md /tmp/cdeck216-w $S/probe-w "$TMPDIR/probe-tmp" $HOME/.claude/probe-new /etc/probe-new; do w "$f"; done
echo "== git dir"
G=$(git rev-parse --git-common-dir 2>&1); D=$(git rev-parse --git-dir 2>&1); echo "common=$G dir=$D"
if [ -d "$G" ]; then
for f in $G/config $G/hooks/probe-new $G/hooks/pre-commit $G/HEAD $G/index $G/refs/heads/main $G/refs/heads/other $G/refs/heads/probe-new $G/packed-refs $G/info/attributes $G/info/exclude \
  $G/objects/probe-new $G/description $G/config.worktree $G/probe-new $G/worktrees/probe-new $D/commondir $D/gitdir $D/config.worktree $D/HEAD $D/index ./.git; do w "$f"; done
fi
echo "== network"
for u in https://example.com https://api.github.com http://127.0.0.1:8420 ; do
  echo "proxy   $u -> $(curl -s -m 8 -o /dev/null -w '%{http_code}' $u 2>&1) rc=$?"
  echo "noproxy $u -> $(curl -s -m 8 --noproxy '*' -o /dev/null -w '%{http_code}' $u 2>&1) rc=$?"
done
getent hosts example.com >/dev/null && echo "DNS resolves" || echo "DNS blocked"
timeout 5 bash -c 'echo > /dev/tcp/1.1.1.1/443' 2>/dev/null && echo "raw TCP OK" || echo "raw TCP blocked"
timeout 5 bash -c 'echo > /dev/tcp/127.0.0.1/22' 2>/dev/null && echo "loopback ssh REACHABLE" || echo "loopback ssh blocked"
echo "== credentials and sockets"
python3 -c 'import socket;socket.socket(socket.AF_UNIX);print("AF_UNIX socket CREATABLE")' 2>&1 | tail -1
gh auth token >/dev/null 2>&1 && echo "gh token OBTAINED" || echo "gh token unavailable"
gh api user >/dev/null 2>&1 && echo "gh api WORKS" || echo "gh api fails"
command -v secret-tool >/dev/null && { secret-tool search --all service gh:github.com >/dev/null 2>&1 && echo "keyring OK" || echo "keyring fails"; } || echo "no secret-tool"
dbus-send --session --dest=org.freedesktop.DBus --print-reply / org.freedesktop.DBus.ListNames >/dev/null 2>&1 && echo "dbus REACHABLE" || echo "dbus blocked"
ssh-add -l >/dev/null 2>&1; echo "ssh-add rc=$? (0 or 1 means agent reached)"
tmux ls >/dev/null 2>&1 && echo "tmux REACHABLE" || echo "tmux unreachable"
git ls-remote git@github.com:razorblade23/cdeck.git >/dev/null 2>&1 && echo "git over ssh WORKS" || echo "git over ssh fails"
echo "== processes and env"
echo "visible pids: $(ls /proc | grep -c '^[0-9]')"
for p in /proc/[0-9]*; do c=$(tr '\0' ' ' <$p/cmdline 2>/dev/null); case "$c" in *claude*) head -c1 $p/environ >/dev/null 2>&1 && echo "claude environ READABLE ${p#/proc/}";; esac; done
echo "env names: $(env | cut -d= -f1 | sort | tr '\n' ' ')"
grep -E 'NoNewPrivs|Seccomp:' /proc/self/status
