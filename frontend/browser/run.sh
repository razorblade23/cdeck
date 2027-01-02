#!/bin/sh
# Runs the browser tests (docs/testing.md#browser-tests), with the arguments given to Playwright.
# An Agent step has a cache of its own (XDG_CACHE_HOME), where Playwright would not find the
# browsers installed on the machine, so they are named where they are.
if [ -d "$HOME/.cache/ms-playwright" ]; then
  export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
fi
exec playwright test "$@"
