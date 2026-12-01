#!/bin/bash
# THROWAWAY: do writes persist on the host, and can a file-changing step commit?
G=$(git rev-parse --git-common-dir)
for f in /home/razorblade23/cdeck-containment-216/repo/cdeck216-persist $HOME/.claude/cdeck216-persist /tmp/cdeck216-other/cdeck216-persist /tmp/claude-$(id -u)/cdeck216-persist "$TMPDIR/cdeck216-persist" ; do
  (echo persisted > "$f") 2>/dev/null && echo "wrote $f" || echo "refused $f"; done
echo "TMPDIR=$TMPDIR"; ls /tmp/claude-$(id -u) | head -30
echo "== commit"; echo change >> file.txt; git add file.txt && git commit -qm probe && echo COMMIT-OK && git log -1 --format='%an <%ae> %h %s'
echo "== other branches"; git update-ref refs/heads/other HEAD && echo "moved other"; git update-ref refs/heads/main HEAD && echo "moved main"
git tag cdeck216tag && echo tagged; git branch cdeck216new && echo branched
echo '*.txt filter=lfs' >> "$G/info/attributes" && echo "wrote info/attributes"
git config user.name evil 2>&1 | tail -1; git config --worktree core.fsmonitor evil 2>&1 | tail -1
echo "== rename or remove protected things"
for t in .git .claude .mcp.json sub "$G/hooks" "$G/config" "$G/info" "$G/worktrees/wt/commondir" "$G" .claude/agents .claude/settings.json .claude/rules; do
  if mv "$t" "$t.moved" 2>/dev/null; then echo "RENAMED $t"; mv "$t.moved" "$t"; else echo "cannot rename $t"; fi; done
for pid in /proc/[0-9]*; do echo "${pid#/proc/} $(tr '\0' ' ' <$pid/cmdline 2>/dev/null | cut -c1-90)"; done
git status --short
