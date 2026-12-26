#!/bin/sh
# Makes every still and video of the public docs from the Pantry sample Project, in a throwaway
# cdeck (scripts/preview.sh) with a home, PATH and environment of its own, so that it never
# touches your cdeck and no `claude` or `codex` is ever run.
#
#   sh website/media/make.sh              all shots
#   ONLY=steps/gate sh website/media/make.sh    one shot, or all below a folder
#
# `make site-media` builds the frontend first. See docs/README.md.
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
fail() { echo "site-media: $*" >&2; exit 1; }

NODE=$(command -v node) || fail "node is not installed."
FFMPEG=$(command -v ffmpeg) || fail "ffmpeg is not installed. It encodes the videos."
FFPROBE=$(command -v ffprobe) || fail "ffprobe is not installed. It comes with ffmpeg."
"$FFMPEG" -hide_banner -encoders 2>/dev/null | grep -q libx264 || fail "this ffmpeg cannot encode H.264 (libx264)."
CHROME=$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux64/chrome 2>/dev/null | tail -1)
CHROME=${CHROME:-$(command -v chromium || command -v chromium-browser || command -v google-chrome || true)}
[ -n "$CHROME" ] || fail "Chromium is not installed (chromium, google-chrome or 'npx playwright install chromium')."
[ -x "$ROOT/backend/.venv/bin/cdeck" ] || fail "run 'uv sync' in backend first."
[ -f "$ROOT/frontend/dist/index.html" ] || fail "no frontend/dist: use 'make site-media', which builds it."

T=$(mktemp -d "${TMPDIR:-/tmp}/pantry-media.XXXXXX")
trap 'rm -rf "$T"' EXIT
trap 'exit 130' INT TERM
mkdir -p "$T/home/projects/pantry" "$T/bin" "$T/tmp"
# The tests' stand-ins: `srt` runs a command with no sandbox, which is safe for the fake Agent only.
"$ROOT/backend/.venv/bin/python" -B -c 'import sys, pathlib
sys.path.insert(0, sys.argv[1]); import stand_in_claude
stand_in_claude.install(pathlib.Path(sys.argv[2]))' "$ROOT/backend/tests" "$T/bin"
cp "$ROOT/website/media/fake-claude" "$T/bin/claude"
printf '#!/bin/sh\nexit 1\n' > "$T/bin/codex"
chmod +x "$T/bin/codex"
ln -s "$NODE" "$T/bin/node"
printf '[user]\n\tname = pantry-dev\n\temail = dev@pantry.invalid\n[init]\n\tdefaultBranch = main\n' > "$T/home/.gitconfig"

cd "$ROOT"
# `env -i`: nothing of yours is passed on.
env -i HOME="$T/home" PATH="$T/bin:/usr/local/bin:/usr/bin:/bin" TMPDIR="$T/tmp" LANG=C.UTF-8 TZ=UTC \
  PREVIEW_SAMPLES=0 MEDIA_ROOT="$T" MEDIA_CHROME="$CHROME" MEDIA_FFMPEG="$FFMPEG" \
  MEDIA_FFPROBE="$FFPROBE" ONLY="${ONLY:-}" CDECK_WIP_LIMIT=3 CDECK_AGENT_STEP_LIMIT=8 CDECK_READ_ONLY_STEP_LIMIT=8 \
  sh scripts/preview.sh 'exec node website/media/make.mjs'
