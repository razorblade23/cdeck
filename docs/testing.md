# Testing

How cdeck's own tests are run. For the commands at a glance, see the [README](../README.md#development).

## Fast and heavy tests

A backend test is **heavy** if it starts a process (tmux, git, a stand-in Agent) or binds a socket. All others are **fast**. Run from `backend/`:

| Command | Runs | Worker processes |
| --- | --- | --- |
| `uv run pytest` | the fast tests | 4 |
| `uv run pytest --full` | all tests | 6 |
| `uv run pytest tests/test_git.py` | everything in the files or tests named, heavy ones too | none |

Naming only directories counts as naming nothing. `-m` and `-n` work as always in pytest and win over the above; `-n 0` runs in one process.

A heavy test has the marker `@pytest.mark.heavy`, or `pytestmark = pytest.mark.heavy` in a module where nearly all are. A test that uses one of the fixtures `tmux`, `session`, `claude`, `codex` or `ollama` is heavy without saying so, and a module may name more such fixtures in a `HEAVY_FIXTURES`. A test that starts a process or binds a socket without being heavy fails and says what to mark.

The tests in `tests/test_sandbox.py` that run a program in a real Sandbox skip where `srt` is not on `PATH`, and inside another Sandbox (`SANDBOX_RUNTIME` is set) if a second one can't start there. Anywhere else a Sandbox that can't start fails them, with the end of `srt`'s error: the machine's Sandbox is broken, and every Agent step on it would fail too.

## The user's own files

No test reaches the user's configuration or data directory: `conftest.py` points `XDG_CONFIG_HOME` and `XDG_DATA_HOME` at nowhere for the whole run, and a test that needs Workflow files asks for the `workflows` fixture.

No test needs `claude`, `codex` or `srt` installed either, except those that say they use the real one and skip without it. The `client` fixture has a Claude Code that counts as installed. A test that calls `create_app` itself and starts a Session passes `agents=installed_agents(settings)` (`backend/tests/installed_agents.py`): without it, the app looks for the real `claude`, and the test passes on your machine and fails in CI.

## The lock on heavy runs

Runs that include a heavy test take turns, whichever worktree they are in: each holds `cdeck-heavy-tests.lock` in the git directory the worktrees share. A run that has to wait says at once which process, in which directory, it waits for, and gives up after 30 minutes (`--lock-wait SECONDS`). Fast runs never wait. The system lets go of the lock when the process that holds it ends, even if it is killed, so there is never one to clean up; the file itself stays and means nothing. Where the lock can't be made, as in a read-only checkout, the run says so and goes on.

## Who runs what

- While working on a change: the test files it affects. An Agent that implements never runs the full suite.
- Before a Pull request: the full suite, once, by whoever opens it. The [example Workflows](workflows/README.md) do that in a step of their own.
- A test that fails outside what a change touches is run again once, alone. If it then passes it is flaky, and that is a bug to report. Nothing retries tests by itself.

A test that waits for something another thread or process does waits for the event, with a time limit, and never assumes that it has happened. A test that cancels a step whose stand-in Agent plays a `sequence` first waits until that Agent was called (`wait_for_calls`), or the next one plays its part. Where a request is made while another is under way, `Meanwhile` waits long for it unless it is `held_back` by that other one.

Each app a test makes is freed with it (`tests/test_apps_do_not_leak.py`). The `client` fixture starts from a copy of a migrated database rather than from the migrations, and keeps it in a file: in memory, all threads share one connection and can undo each other's changes.

The code for all this is `backend/tests/heavy_tests.py`.

## Testing a step directly

The code of a step reaches `Runs` through the `RunContext` Protocol ([ADR-0054](adr/0054-step-code-reaches-runs-through-a-runcontext-protocol.md)).
`backend/tests/step_context.py` has `StepContext`, the real `Runs` over the `client` fixture's database, git and GitHub that records how a step settled (`succeed`, `fail`, `wait_at_gate`, and `settle` with the `Progress` it was given, in `settled`) and never begins the next step (see [Step kinds](step-kinds.md)).
A test makes a Run over HTTP as usual, then calls the step with the context: no observer thread is needed.
The race rules (a Cancel or a Retry during the outside part of a transaction) are tested once, in `backend/tests/test_run_context.py`.

## A new table with Task or Run ids

The database enforces no foreign key, so `tests/test_task_deletion.py` deletes a Task and looks at every column of the models that is a foreign key or ends in `_id`. When it fails for a new column:

1. Class the column: `CLEANED` (no row holds the deleted id afterwards), `KEPT` (something stays on purpose, with the reason) or `NOT_A_TASK_OR_RUN_ID`.
2. For the first two, give `_seed` a row that holds the deleted Task's id or one of its Runs', and another Task's row that must survive.
3. Clean it up: a Workflow's table in `workflows/task_deletion.py` (or `cancelling.delete_runs` for a Run id), the board's own in `board/tasks.py` (`_delete_rows`).

## CI

GitHub Actions checks each Pull request with three jobs side by side: `checks` (the backend's lint and format check, and the frontend's lint, tests and build), `backend-tests (fast)` and `backend-tests (heavy)`. The last two together run what `uv run pytest --full` does. Nothing runs for a push to `main`, or for a Pull request that changes only Markdown files or `docs/images/`, and a newer push ends the run of the one before. `make lint` runs the same lint and format checks locally (the backend's, then the frontend's lint).

The full suite is still run locally before a Pull request. A runner has no `srt`, so the tests in `tests/test_sandbox.py` that need a real Sandbox are skipped there: a green Pull request doesn't show that they pass.

To run the same jobs on a branch without a Pull request: **Actions → CI → Run workflow**, or `gh workflow run ci.yml --ref BRANCH`.

### Changelog

The changelog workflow (`.github/workflows/changelog.yml`) runs on each merged Pull request.
It appends the title of the Pull request under **Unreleased** in `CHANGELOG.md`, newest first, and pushes the commit to `main`.
The `skip-changelog` label leaves a Pull request out.
