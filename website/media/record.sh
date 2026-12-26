#!/bin/sh
# Records the Sessions and the Run that the sample `sessions` replays, from the REAL `claude`, with
# your own login. It costs usage. Only for making them again: `make site-media` never runs this.
#
#   sh website/media/record.sh DIRECTORY                          all of them
#   SCENES='cook-times run' sh website/media/record.sh DIRECTORY  some
#
# The raw recordings go to DIRECTORY, outside the repository: they hold paths of this machine. Then
# `python3 website/media/scrub.py DIRECTORY` checks them and writes recordings/. See docs/website.md.
#
# It runs in a throwaway cdeck (scripts/preview.sh), with a repository, tmux, PATH and git identity of
# its own. `claude` gets your home, as that is where it finds its login, but none of your settings,
# hooks, plugins, skills or MCP servers. It keeps the conversations in ~/.claude/projects, as ever.
set -eu
[ $# -eq 1 ] || { echo "usage: sh website/media/record.sh DIRECTORY" >&2; exit 2; }
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$1"
RAW=$(cd "$1" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/rec.XXXXXX")
trap 'rm -rf "$T"' EXIT
trap 'exit 130' INT TERM
mkdir -p "$T/home/projects/pantry" "$T/bin"
CLAUDE=$(readlink -f "$(command -v claude)")
ln -s "$(command -v node)" "$T/bin/node"
SRT=$(command -v srt || true)
[ -z "$SRT" ] || ln -s "$(readlink -f "$SRT")" "$T/bin/srt"
# The shell of the Agent's commands reads none of your profiles, which could put another `cdeck`,
# your own, before the throwaway's.
cat > "$T/bin/bash" <<'SH'
#!/bin/sh
exec /bin/bash --noprofile --norc "$@"
SH
chmod +x "$T/bin/bash"
# For the check before any Agent runs: what a Session's `cdeck` reaches (record.mjs).
cat > "$T/bin/claude" <<SH
#!/bin/sh
# cdeck knows the Task's Worktree once its Session is open, after 3 s.
sleep 5
"$T/bin/bash" -lc 'command -v cdeck; echo "\$CDECK_URL"; cdeck task list' > "$T/reached.new" 2>&1
mv "$T/reached.new" "$T/reached"
sleep 60
SH
chmod +x "$T/bin/claude"
printf '[user]\n\tname = pantry-dev\n\temail = dev@pantry.invalid\n[init]\n\tdefaultBranch = main\n' > "$T/gitconfig"

cd "$ROOT"
env -i HOME="$HOME" USER="${USER:-}" PATH="$T/bin:/usr/local/bin:/usr/bin:/bin" TMPDIR="${TMPDIR:-/tmp}" LANG=C.UTF-8 TZ=UTC \
  SHELL="$T/bin/bash" CLAUDE_CODE_SHELL="$T/bin/bash" GIT_CONFIG_GLOBAL="$T/gitconfig" \
  IS_DEMO=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 \
  CDECK_CLAUDE_ARGS="--setting-sources project --strict-mcp-config --no-chrome --permission-mode default" \
  CDECK_HANDOFF_SUMMARY=true CDECK_WIP_LIMIT=20 CDECK_AGENT_STEP_LIMIT=2 \
  PREVIEW_SAMPLES=0 MEDIA_ROOT="$T" RECORD_CLAUDE="$CLAUDE" RECORD_TO="$RAW" SCENES="${SCENES:-}" \
  sh scripts/preview.sh 'exec node website/media/record.mjs'
