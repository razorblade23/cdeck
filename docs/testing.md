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

Every run ends with the reason for each skipped test, next to the names of the failures and errors (`addopts` in `backend/pyproject.toml`).

A heavy test has the marker `@pytest.mark.heavy`, or `pytestmark = pytest.mark.heavy` in a module where nearly all are. A test that uses one of the fixtures `tmux`, `session`, `claude`, `codex` or `ollama` is heavy without saying so, and a module may name more such fixtures in a `HEAVY_FIXTURES`. A test that starts a process or binds a socket without being heavy fails and says what to mark.

The tests that run a program in a real Sandbox skip where `srt` is not on `PATH` ([as in CI](#what-a-green-pull-request-does-not-cover)). Those in `tests/test_sandbox.py` also skip inside another Sandbox (`SANDBOX_RUNTIME` is set) if a second one can't start there. Anywhere else a Sandbox that can't start fails them, with the end of `srt`'s error: the machine's Sandbox is broken, and every Agent step on it would fail too. Some make a home of their own, `backend/tests/.whole-home-*`, with a copy of your Claude Code or Codex login, and delete it when they end. The copy has no refresh token, as a step can renew its login and could use up the one yours has; a login with under 10 minutes left skips them. Two tests use a made-up, expired login instead, and send it to the Agent's real login server, which refuses it. A killed run leaves it behind: delete it. Git ignores these folders.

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

## Browser tests

They drive cdeck in Chromium, at a phone's and a desktop's width, with [Playwright](https://playwright.dev/). They are in `frontend/browser/`. Run them from `frontend/`:

```sh
npm run test:browser                               # all of them, at both widths
npm run test:browser -- gate                       # the files whose name holds "gate"
npm run test:browser -- gate --project=phone       # the same, at the phone's width alone
```

The command builds the frontend first. It needs `uv sync` in `backend/`, `npm ci` in `frontend/`, tmux, and Chromium, which `npx playwright install chromium` installs (`make install` does all but tmux). `make test-full` runs them after the other tests, and [CI](#ci) in a job of its own.

Each test gets a cdeck of its own, which [`scripts/preview.sh`](agents/parallel-work.md#the-users-own-cdeck) starts with its sample data and stand-ins and deletes after it. So a test never touches your own cdeck or what another test did, at the other width either, and runs in several worktrees don't meet. Nothing retries a test.

A failed test leaves a screenshot of the page, a trace (`npx playwright show-trace FILE`) and that cdeck's log in `frontend/test-results/`, which the next run empties. CI uploads the folder.

### Adding a test

Add a file `NAME.spec.ts` to `frontend/browser/`. Take `test` and `expect` from `./fixtures.ts`: `page.goto('/board')` then opens a page of the test's own cdeck. Find things as a user does, by role, label and text.

The fixture `cdeck` has the address (`cdeck.url`) and `cdeck.sh(COMMANDS)`, which runs commands in `preview.sh`'s shell and returns what they print. The head of that script lists the sample data, its variables and the functions that add states:

```ts
await cdeck.sh('live_session')
await page.goto(`/tasks/${await cdeck.sh('echo "$LIVE"')}/terminal`)
await cdeck.sh('reply "Done."')
```

No address opens a Task on the Board: `./board.ts` gets to one as a user does, at both widths.

A state that no sample has belongs in `preview.sh`, as a variable or a function, not in a test's own seeding.

### Page rules

`pageRules.spec.ts` checks the rules of [UI patterns](ui-patterns.md) that every main page and drawer must keep:

| Rule | A fault is |
| --- | --- |
| `focus` | The keyboard focus on the page's body after a press that opens, closes or changes something. |
| `tab` | A control Tab or Shift+Tab never reaches, one that keeps the key, one reached while a layer hides it, or a panel, form or popover that the key doesn't get out of. A dialog may keep Tab inside, and so may the Task panel at the phone's width, where it fills the window. A live Terminal that takes your typing keeps Tab by design. |
| `size` | At the phone's width, a button, link or fold under 44px tall. A link within a sentence, and what [UI patterns](ui-patterns.md#known-gaps) calls lower on purpose, are not. |

The pages and drawers are listed in `pages.ts`: a new one is added there, with how to open and close it by the keyboard, the sample content it must show before it is checked, and, if it has a `scope`, whether it is `modal`, that is, a dialog that may keep Tab inside. A `scope` that matches nothing or holds no control fails the test. One that closes as Tab leaves it, as a Card's menu does, is walked only until then, and opened again for Shift+Tab.

The faults that exist now are listed in `knownFailures.ts`, each with its page, rule, controls and the Task that is to fix it. A `size` entry also says how many small controls have each name. Only a fault that isn't listed fails the tests, and so does a listed one that is gone, one small control more or fewer, or an entry whose page isn't checked: the Task that fixes a fault takes it off the list. A new entry needs an open Task. The message names the page, the rule and the control as the list does, so it can be copied from there. `rules.spec.ts` shows that each rule fails on a page that breaks it.

The list can hide some new faults:

- A `tab` entry that names a layer ("reaches controls behind …") covers every control behind that layer, new ones too.
- The walk stops at the first control that doesn't let Tab out, so what comes after it isn't checked until that fault is fixed.
- A `size` count says how many controls of a name are small, not which: one that is fixed and another that appears under the same name cancel out.
- A `focus` fault is reported once the focus has stayed on the body for 3 seconds. One dropped more than a moment after the focus had settled is not seen.

### In an Agent's Sandbox

Chromium can't use its own sandbox there; Playwright already starts it with `--no-sandbox`. It needs Unix sockets, and read access to `~/.cache/ms-playwright`: in a Workflow, give the step a Grant with `unix_sockets: true` and `read: [~/.cache/ms-playwright]`. The step can't download Chromium, so install it on the machine beforehand. `npm run test:browser` finds it there although a step has a [cache of its own](workflows/spec.md).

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

## Type check

[ty](https://docs.astral.sh/ty/) checks a part of the backend, so that a signature of `Runs`, a Step kind or an Agent adapter that no longer satisfies its Protocol is reported before the code runs. Ruff can't check that. Run it from `backend/`, or with `make lint`:

```sh
uv run ty check
```

It covers `Runs` and the building of an Attempt's request, `RunContext`, the Step kinds and the Agents, and nothing else of the backend; the paths are in `[tool.ty.src]` in `backend/pyproject.toml`.

A Protocol is compared with a class only where checked code uses the one as the other: `Runs` passes itself to step code, `step_kinds/registry.py` returns every kind as a `StepKind`, and `agents/registry.py` gives each adapter to `Agent`. ty names one missing or different member at a time.

ty is locked to an exact version, so that a release can't break CI by itself; raise it on purpose. The one finding that is ignored is the import of `reporting` in the hook scripts of `agents/`, which run as plain files too.

## CI

GitHub Actions checks each Pull request with four jobs side by side: `checks` (the backend's lint, format and [type check](#type-check), the frontend's lint, tests and build, and the [generated API types](#generated-api-types)), `backend-tests (fast)`, `backend-tests (heavy)` and `browser-tests` (the [browser tests](#browser-tests)). The two `backend-tests` together run what `uv run pytest --full` does. None of them runs for a push to `main`, or for a Pull request that changes only Markdown files, `docs/images/` or `website/`, and a newer push ends the run of the one before. `make lint` runs the same lint, format and type checks locally (the backend's, then the frontend's lint).

The full suite is still run locally before a Pull request.

### Generated API types

`frontend/src/api/schema.d.ts` is generated from the backend's API, and `checks` fails if it no longer matches. It regenerates the file against a [throwaway cdeck](agents/parallel-work.md#the-users-own-cdeck), shows the difference and names the command that fixes it. Run that from the repository's root, after `uv sync` in `backend/` and `npm ci` in `frontend/`, and commit the file:

```sh
sh scripts/preview.sh 'cd frontend && API_URL=$URL npm run gen:api'
```

### The public docs

A second workflow, `Website`, runs for a Pull request that changes `website/`, `README.md` or the Workflow schema.
It builds [the public docs](website.md), which fails on a broken link within the site or from the README to it, and runs two backend test files: every Workflow example on the pages is one cdeck accepts (`test_website_examples.py`), and the recorded Sessions hold nothing personal and can be replayed (`test_website_recordings.py`).
On a push to `main` it also publishes the site.
The pictures are never remade there.

### What a green Pull request does not cover

| Not covered | Why |
| --- | --- |
| The tests that run a program in a real Sandbox, in `tests/test_sandbox.py` | A runner has no `srt`, so they are skipped. One of them is a fast test, which only needs `srt` on `PATH`. |
| Whole Agents in a Sandbox (`tests/test_whole_agent_sandbox.py`) | A runner has no `srt`, no `claude` or `codex` and no login of theirs, so all are skipped. |
| MCP servers in a Sandbox (`tests/test_mcp_server_sandbox.py`) | The same: all are skipped. |
| `test_the_real_srt_sandbox_refuses_what_is_not_granted` in `tests/test_verify_steps.py`, a Verify step in a real Sandbox | No `srt`: skipped. |
| The real Claude Code, Codex, Ollama and GitHub, outside the tests above | The tests use stand-ins and fakes, on a runner and locally alike. |
| Most of the frontend's components (`.tsx`) at work | The [browser tests](#browser-tests) drive the flows they have. Other tests render only these: the Run page and its **Merge** button (`frontend/src/workflows/runPageMergeButton.test.ts`), the Merge dialog (`frontend/src/tasks/mergeDrawer.test.ts`), the Notes of a Task's timeline (`frontend/src/tasks/TimelineNotes.test.ts`), the Terminal's screen (`frontend/src/terminal/endedTerminalTab.test.ts`), quick capture (`frontend/src/ideas/QuickCapture.test.ts`) and Continue fresh in the bars and in the Task panel (`frontend/src/tasks/continueFreshBarRefusal.test.ts`, and `frontend/src/tasks/ContinueFreshFocus.test.ts` for the panel alone), on a stand-in for the browser, and, to static HTML, what a Parent Task's Card and Child Tasks heading say of their progress (`frontend/src/tasks/childTasksProgress.test.ts`) and the Markdown component (`frontend/src/markdown/taskReference.test.ts`). All else gets only the lint, the type check and the build. |
| Anything at all, in a Pull request that changes only Markdown files or `docs/images/` | CI doesn't run for it (one that changes `website/` or `README.md` gets the [check of the public docs](#the-public-docs)), though tests read some Markdown files, such as `backend/src/cdeck/cli/guide.md` and `docs/workflows/spec.md`. |

Real Sandbox tests are kept out of GitHub by decision: CI gets no Sandbox setup (no `srt`, `bwrap` or AppArmor installation) and no credentials. Only the full suite run locally runs them, on a machine that has what they need; the skip reasons at the end of the run say what didn't.

To run the same jobs on a branch without a Pull request: **Actions → CI → Run workflow**, or `gh workflow run ci.yml --ref BRANCH`.

### Changelog

The changelog workflow (`.github/workflows/changelog.yml`) runs on each push to `main` and looks up the Pull request whose merge made it. A direct push has none and adds nothing.
It appends the title of the Pull request under **Unreleased** in `CHANGELOG.md`, newest first, and pushes the commit to `main`.
The `skip-changelog` label leaves a Pull request out, if it is there before the merge.

Don't move it to `pull_request_target`: GitHub blocks that event on public repositories unless an Actions policy allows it. Such a run ends as `startup_failure`, and only the run's web page says why.

### Releases

cdeck's version is the one in `backend/pyproject.toml`.
Each release has a tag of that name with a `v`, such as `v0.2.0`; 0.1.0 came before the tags and has none.

To make a release: **Actions → Changelog → Run workflow** on `main`, or `gh workflow run changelog.yml -f bump=minor`.
`bump` is the part of the version to raise: `patch` for fixes only, `minor` for anything new, `major` when you decide so.

The workflow then:

1. raises the version in `backend/pyproject.toml` and `backend/uv.lock`;
2. renames **Unreleased** in `CHANGELOG.md` to the version and date, with a new, empty **Unreleased** above it;
3. pushes that commit to `main` together with its tag.

It fails and pushes nothing if nothing is unreleased, or if `main` moved while it ran; in the second case, run it again.
It runs no tests, so release a `main` whose Pull requests were green.
It waits for the changelog runs of earlier merges, so start it after the last merge you want in the release.

## Coverage

The coverage workflow (`.github/workflows/coverage.yml`) measures the branch coverage of the backend's `cdeck` package over all backend tests, and the line coverage of the frontend's `src/` over all its tests. It only reports: there is no threshold, and nothing goes to an outside service.

It runs every Monday on `main`, and on request: **Actions → Coverage → Run workflow**, or `gh workflow run coverage.yml --ref BRANCH`. It doesn't run on Pull requests, as CI already takes about 11 minutes there and measuring makes tests slower. A plain local `uv run pytest` or `npm test` measures nothing.

Read the result on the run's page:

- The summary has three lines:
  - Backend: the total percentage (lines and branches together), and how many of all branches are covered.
  - `.ts` modules and `.tsx` components: the percentage of lines covered. The frontend has a line for each, so that the components, few of which a test loads, neither hide in the modules' figure nor drag it down.
- The artifact `coverage-html` holds the HTML reports, in `backend/`, `modules/` and `components/`.

The fast and the heavy tests run on runners of their own, selected as in CI, and the report job combines their data. If a group's tests fail or its data is missing, the line says **Partial figure** (or **no figure**) and names the group, and the run fails. The frontend's tests are one group, run by the report job.

### The frontend's lines

[c8](https://github.com/bcoe/c8) measures what `npm test` runs. `npm run coverage` in `frontend/` collects the data, then `npm run coverage:modules` and `npm run coverage:components` write one HTML report each to `htmlcov/`.

Every file counts, also one that no test loads. Left out are the test files and the type declarations (`*.d.ts`, the generated API types among them).

The figures are rougher than the backend's:

- There is no branch figure: c8 counts a file that no test loads as a single branch, whatever is in it.
- Every line of a file is a line, comments, blank lines and types included. A module of types only is never loaded, so it counts as not covered.

### Processes the tests start

Python processes that tests start are counted too (`patch = ["subprocess"]` in `backend/pyproject.toml`), with two exceptions, so the figure is lower than what the tests really run:

- Those started with `python -S`, which skips the site packages coverage starts from: the supervisor, the session hooks, the status line and Ollama's step. Their code counts only where a test runs it in its own process.
- Those ended by `SIGKILL` can't save their data. `coverage combine` may warn about a file one left half written, and skips it.
