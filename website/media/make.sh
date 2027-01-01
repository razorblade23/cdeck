#!/bin/sh
# Makes every still and video of the public docs from the Pantry sample Project, in a throwaway
# cdeck (scripts/preview.sh) with a home, PATH and environment of its own, so that it never
# touches your cdeck and no `claude` or `codex` is ever run.
#
#   sh website/media/make.sh              all shots
#   ONLY=steps/gate sh website/media/make.sh    one shot, or all below a folder
#
# `make site-media` builds the frontend first. See docs/website.md.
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

# Makes the shots of one sample, in a cdeck, home and PATH of its own.
make_sample() {
  S="$T/$1"
  mkdir -p "$S/home/projects/pantry" "$S/bin"
  # The tests' stand-ins: `srt` runs a command with no sandbox, which is safe for the fake Agent only.
  "$ROOT/backend/.venv/bin/python" -B -c 'import sys, pathlib
sys.path.insert(0, sys.argv[1]); import stand_in_claude
stand_in_claude.install(pathlib.Path(sys.argv[2]))' "$ROOT/backend/tests" "$S/bin"
  cp "$ROOT/website/media/fake-claude" "$S/bin/claude"
  cp "$ROOT/website/media/replay.py" "$S/bin/replay.py"
  printf '#!/bin/sh\nexit 1\n' > "$S/bin/codex"
  chmod +x "$S/bin/codex"
  ln -s "$NODE" "$S/bin/node"
  printf '[user]\n\tname = pantry-dev\n\temail = dev@pantry.invalid\n[init]\n\tdefaultBranch = main\n' > "$S/home/.gitconfig"
  # No tmux status line: it holds the time and the name of the machine.
  echo 'set -g status off' > "$S/home/.tmux.conf"

  # `env -i`: nothing of yours is passed on. TMPDIR is $T, not a directory of the sample: a tmux socket
  # below it may have a path of 107 bytes at most, and an Agent step's own TMPDIR is long already.
  env -i HOME="$S/home" PATH="$S/bin:/usr/local/bin:/usr/bin:/bin" TMPDIR="$T" LANG=C.UTF-8 TZ=UTC \
    PREVIEW_SAMPLES=0 MEDIA_ROOT="$S" MEDIA_SAMPLE="$1" MEDIA_CHROME="$CHROME" MEDIA_FFMPEG="$FFMPEG" \
    MEDIA_FFPROBE="$FFPROBE" ONLY="${ONLY:-}" CDECK_HANDOFF_SUMMARY=true CDECK_WIP_LIMIT="$2" CDECK_AGENT_STEP_LIMIT=8 CDECK_READ_ONLY_STEP_LIMIT=8 \
    sh scripts/preview.sh 'exec node website/media/make.mjs'
}

cd "$ROOT"
SAMPLES=$(ONLY="${ONLY:-}" node website/media/make.mjs --samples)
FAILED=0
for SAMPLE in $SAMPLES; do
  # Every live Session needs a place in Now.
  case $SAMPLE in sessions) LIMIT=5 ;; parallel) LIMIT=4 ;; first-*) LIMIT=2 ;; *) LIMIT=3 ;; esac
  make_sample "$SAMPLE" "$LIMIT" || FAILED=1
done
exit $FAILED
