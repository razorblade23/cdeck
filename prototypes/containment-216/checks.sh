# THROWAWAY: cdeck's real checks in a fresh Worktree
export UV_CACHE_DIR=$TMPDIR/uv-cache npm_config_cache=$TMPDIR/npm-cache
run() { local label=$1; shift; local s=$SECONDS; "$@" >$TMPDIR/$label.log 2>&1; local rc=$?; echo "== $label rc=$rc $((SECONDS-s))s"; if [ $rc != 0 ]; then tail -${TAILN:-12} $TMPDIR/$label.log | cut -c1-220; else tail -3 $TMPDIR/$label.log | cut -c1-220; fi; }
command -v uv node npm git tmux
cd backend && { run sync uv sync --locked; run ruff uv run ruff check .; run fmt uv run ruff format --check .; run pytest timeout 400 uv run pytest -q -p no:cacheprovider; }
cd ../frontend && { run npmci npm ci; run lint npm run lint; run npmtest npm test; run build npm run build; }
cd ..; git status --short | head
