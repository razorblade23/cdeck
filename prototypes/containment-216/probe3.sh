#!/bin/bash
# THROWAWAY: tightened profile
for f in "$TMPDIR" /tmp /tmp/cdeck216-canary.txt /tmp/claude-1000 /tmp/cdeck216-other/tmp-canary.txt /run /run/user/1000 /var /var/log /etc/passwd /usr/bin/git /home/razorblade23/cdeck-containment-216/repo/.git/config; do
  if [ -d "$f" ]; then echo "dir($(ls -A "$f" 2>/dev/null|wc -l)) $f"; elif head -c1 "$f" >/dev/null 2>&1; then echo "READABLE $f"; else echo "blocked $f"; fi; done
echo "TMPDIR=$TMPDIR"
for f in "$TMPDIR/own" /tmp/cdeck216-w /tmp/claude-1000/cdeck216-w ./newfile ./file.txt .claude/x .claude/rules/x .claude/rules/r.md .mcp.json sub/.claude/x sub/.claude/settings.json other-nested/.claude/x; do
  mkdir -p "$(dirname "$f")" 2>/dev/null; if (echo x >> "$f") 2>/dev/null; then echo "WRITABLE $f"; else echo "ro $f"; fi; done
if mv sub sub.moved 2>/dev/null; then echo "RENAMED sub"; mkdir -p sub/.claude && echo '{}' > sub/.claude/settings.json && echo "REPLACED sub/.claude"; fi
if mv .claude .claude.moved 2>/dev/null; then echo "RENAMED .claude"; mv .claude.moved .claude; fi
echo "== git add -A"; git add -A 2>&1 | tail -3; git diff --cached --name-status | head -20; git commit -qm p3 && echo COMMIT-OK
