# Setup

## Requirements

Python 3.12+, uv, Node 24+, tmux. [Parallel Sessions](worktrees.md#parallel-sessions) needs git 2.31 or newer, and the Run page's check for [conflicts between Tasks](workflows/using.md#evidence) needs 2.38 or newer. Sessions need [Claude Code](https://claude.com/claude-code) (`claude`) or [Codex](sessions.md#codex) (`codex`, logged in). An [Agent step](workflows/spec.md#the-sandbox-around-the-whole-agent-process-adr-0057), whichever Agent, and the [Verify commands](workflows/spec.md) of one need [Anthropic's sandbox runtime](https://github.com/anthropic-experimental/sandbox-runtime) (`npm install -g @anthropic-ai/sandbox-runtime@0.0.84`, then `srt` on cdeck's `PATH`), with `bwrap`, `socat` and [ripgrep](https://github.com/BurntSushi/ripgrep) (`rg`), which must be a real program on `PATH`: a shell function, such as the `rg` Claude Code defines in your shell, doesn't count (a script that runs Claude Code's own binary as `rg`, `ARGV0=rg exec /path/to/claude "$@"`, does). The `node` on cdeck's `PATH` may be a version manager's shim, such as mise's or asdf's: cdeck asks it for the real program, in its own environment, and runs `srt` with that. The shim must find a version when run from `/` with cdeck's environment: set a global one, or have a real `node` later on `PATH`. If it can't, every Agent step fails with what it printed: put the real Node's `bin` folder first on `PATH` and restart cdeck. A Codex step also needs the real `node` beside `codex`, as its launcher is a script. An Agent step that names an [MCP server](workflows/spec.md#mcp-servers-adr-0058) runs the server in a second `srt` inside the first, so that `srt`, its real `node` and the real `rg` must be readable from there too (cdeck allows them), and the server's own command (`uv`, say) must be found on `PATH` or in a directory its Grants let it read. Syncing Issues needs the [GitHub CLI](https://cli.github.com/) (`gh`), logged in with `gh auth login`.

The [memory limit of each step](sessions.md#memory-per-step) is optional: without what it needs, steps run as they would otherwise, with no limit. It needs Linux with systemd's user manager, reached with `busctl` and `systemctl --user`, and systemd 253 or later for [all of it](workflows/spec.md#a-steps-memory-adr-0083).

Remaking the pictures of the public docs, which only a change to them calls for, needs a [few more programs](website.md#pictures-and-videos), among them ffmpeg and Chromium.

Working on cdeck itself also takes Playwright's Chromium, which the [browser tests](testing.md#browser-tests) drive. `make install` downloads it into `~/.cache/ms-playwright`, as does `npx playwright install chromium` in `frontend/`. Its version follows that of `@playwright/test` in `frontend/package-lock.json`, so install again after that changes. If it doesn't start for want of system libraries, `npx playwright install --with-deps chromium` installs those too, with `sudo`.

The [setup wizard](../scripts/setup-wizard.sh) installs what cdeck needs to run and checks it, and can be run again at any time. It gets Playwright's Chromium only as part of the `make install` it runs, and neither checks it nor installs the programs for the pictures.

### Checking the Sandbox

`srt` is cdeck's only way to run a Run's programs, and nothing turns it off: without it Sessions still work, but every Agent step fails with what is missing. With bubblewrap, `socat` and ripgrep from your distribution (`bubblewrap`, `socat` and `ripgrep` on apt, dnf, pacman and zypper), check it with one command in a settings file of its own:

```sh
echo '{"network":{"allowedDomains":[],"deniedDomains":[]},"filesystem":{"denyRead":[],"allowWrite":[],"denyWrite":[]}}' > /tmp/srt-check.json
srt --settings /tmp/srt-check.json -- echo ok
```

Ubuntu 23.10 and later stop unprivileged programs from making user namespaces (`kernel.apparmor_restrict_unprivileged_userns=1`), and bubblewrap needs them. Recent Ubuntu releases ship an AppArmor profile for `bwrap` that allows it; where the check above fails for want of one, the wizard offers to add one for the `bwrap` program alone, `/etc/apparmor.d/cdeck-bwrap`:

```text
abi <abi/4.0>,
include <tunables/global>

profile cdeck-bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,

  include if exists <local/cdeck-bwrap>
}
```

Load it with `sudo apparmor_parser -r /etc/apparmor.d/cdeck-bwrap`. Don't turn the restriction off for the whole machine instead.

## Running it for real

```sh
make serve          # builds the frontend, then serves everything on :8420
```

Settings come from `CDECK_*` environment variables or `backend/.env`; see [Settings](#settings).

cdeck has no login and listens on `127.0.0.1` unless `CDECK_HOST` says otherwise.

### Allowed hosts

cdeck only answers for host names on its allow list, so that other websites open in your browser can't reach it, by DNS rebinding included. `localhost`, `127.0.0.1` and `::1` are always on it. `CDECK_ALLOWED_HOSTS` adds more, separated by commas, each without a scheme or port:

```sh
CDECK_ALLOWED_HOSTS=machine.tailnet-name.ts.net
```

This covers the whole app: API, pages and WebSockets. A request for any other host name is refused, and so is a request from a page whose origin differs from the host name and port the request is for. If you point `CDECK_HOST` at another address and browse to it, add that address (or the name you use for it) too.

### Over Tailscale with HTTPS

[`tailscale serve`](https://tailscale.com/kb/1312/serve) gives cdeck an HTTPS address on your tailnet while it keeps listening on localhost only. Browsers allow clipboard access over HTTPS, but not over plain HTTP to another machine.

1. Enable [HTTPS certificates](https://tailscale.com/kb/1153/enabling-https) for your tailnet. This publishes the machine and tailnet names in public certificate logs.
2. Set `CDECK_ALLOWED_HOSTS` to this machine's full Tailscale name, such as `machine.tailnet-name.ts.net`, and restart cdeck.
3. Run `tailscale serve --bg 8420`, then open `https://machine.tailnet-name.ts.net`.

Anyone on your tailnet who can reach that address can use cdeck. Use `tailscale serve`, never `tailscale funnel`, which publishes it to the internet.

## Settings

Each setting is an environment variable, or a line in a `.env` file in the directory cdeck is started in, which for `make serve` is `backend/`. An environment variable wins over the file. [`.env.example`](../.env.example) is a starting point to copy to `backend/.env`.

cdeck reads them when it starts, so restart it after a change. A value it can't accept stops it from starting. A name it doesn't know is ignored, so check the spelling of a setting that seems to do nothing. A true or false setting also takes `1` or `0`, `yes` or `no` and `on` or `off`.

### Server

| Setting | Default | Values | What it does |
| --- | --- | --- | --- |
| `CDECK_HOST` | `127.0.0.1` | An address or host name | The address cdeck listens on. `make dev-backend` takes no notice of it. See [Security](#security). |
| `CDECK_PORT` | `8420` | A port number | The port cdeck listens on. `make dev-backend` takes no notice of it. |
| `CDECK_ALLOWED_HOSTS` | empty | Host names separated by commas, without scheme or port | Host names cdeck answers for besides `localhost`, `127.0.0.1` and `::1`. See [Allowed hosts](#allowed-hosts). |
| `CDECK_DATABASE_URL` | `sqlite:///./cdeck.db` | A SQLAlchemy URL of an SQLite database | Where cdeck keeps its data. A relative path is taken from the directory cdeck is started in. |
| `CDECK_FRONTEND_DIST` | `frontend/dist` of this checkout | A directory | The built frontend served at `/`. If it has no `index.html`, cdeck serves only the API. |
| `CDECK_BACKUP_ENABLED` | `true` | `true` or `false` | Whether the database is [backed up](#backups) once a day. |
| `CDECK_BACKUP_DIR` | `backups` beside the database file | A directory | The folder the backups go in. It is made if it is missing. |
| `CDECK_WIP_LIMIT` | `2` | A whole number, 1 or more | The [WIP limit](board.md#board-layout): how many Tasks Now may hold at once, across all Projects. Now's heading turns amber above one fewer, never below 1. Lowering it leaves the Tasks already in Now where they are. |

### Sync, Sessions and Notifications

| Setting | Default | Values | What it does |
| --- | --- | --- | --- |
| `CDECK_SYNC_TIMER_ENABLED` | `true` | `true` or `false` | Whether every Project with a GitHub repo is Synced at startup and then on an interval. |
| `CDECK_SYNC_INTERVAL_SECONDS` | `300` | Above 0, at most 86400 | The seconds between those Syncs. |
| `CDECK_SESSION_WATCH_ENABLED` | `true` | `true` or `false` | Whether cdeck checks tmux for Sessions that appear, change or end. See [Live updates](board.md#live-updates) for what stops with it off. |
| `CDECK_SESSION_WATCH_INTERVAL_SECONDS` | `1` | Above 0, at most 3600 | The pause between two checks. It also paces the writing of [Handoff notes](handoff-notes.md#handoff-notes) and the clean-up of [uploaded files](terminal.md#images-and-files): images of ended Sessions, and files of Tasks that are removed or in Done. It does so with the watch off too. |
| `CDECK_NOTIFICATION_DELAY_SECONDS` | `10` | Above 0, at most 3600 | How long a Session must have been Needs input or Ready before a [Notification](notifications.md#what-notifies) is sent. |
| `CDECK_CLAUDE_ARGS` | empty | Arguments, split as a shell would split them | Extra arguments for the `claude` of every [Session](sessions.md#sessions). Agent steps of Workflows and the Handoff note's model call don't get them. A [chosen model](sessions.md#choosing-a-model), or a set Default model, replaces a `--model` given here. |
| `CDECK_CODEX_ARGS` | empty | Arguments, split as a shell would split them | Extra arguments for the `codex` of every [Codex Session](sessions.md#codex). |
| `CDECK_HANDOFF_SUMMARY` | `true` | `true` or `false` | Whether a model call condenses an ended Session's last exchange into its Task's [Handoff note](handoff-notes.md#the-model-call-its-cost-and-how-to-turn-it-off). |
| `CDECK_HANDOFF_MODEL` | `haiku` | A model, as `claude --model` takes it | The model that call uses for a Claude Code Session. |
| `CDECK_CODEX_HANDOFF_MODEL` | `gpt-6-luna` | A model, as `codex -m` takes it | The model that call uses for a Codex Session. |

### Workflows

| Setting | Default | Values | What it does |
| --- | --- | --- | --- |
| `CDECK_AGENT_STEP_LIMIT` | `1` | A whole number, 1 or more | The Agent step limit: how many Agent steps that change files may run at once in each Project, so Runs in different Projects don't hold each other up. Sessions don't count. The others are [Queued](workflows/using.md#queued-runs). It once counted all Projects together, so an existing `2` now means 2 per Project. Read-only steps are not counted here but under the next limit. |
| `CDECK_READ_ONLY_STEP_LIMIT` | `3` | A whole number, 1 or more | The Read-only step limit: how many read-only steps may run at once in each Project, so a triage doesn't wait behind a long build. They are Agent steps with `changes_files: false` and Model steps on Claude (also a local Attempt's fallback on Claude). Sessions don't count. The others are Queued. |
| `CDECK_AGENT_STEP_CEILING` | unset (no ceiling) | A whole number, 1 or more | The Agent step ceiling: how many steps of both kinds may run at once across all Projects together, to protect this machine and the Plan. Below the limits, it is the one that holds. Leave it out for no ceiling: an empty value is refused. |
| `CDECK_PLAN_HOLD_PERCENT` | unset (no hold) | A whole number from 1 to 100 | Holds an Agent step Queued while either [Plan limit](workflows/using.md#plan-limits) is at or above this percent. Leave it out to turn the hold off: an empty value is refused. |
| `CDECK_RUN_OBSERVER_ENABLED` | `true` | `true` or `false` | Whether cdeck looks at unfinished Runs to carry them on. With `false`, a Run doesn't move past an Agent step that has ended, a Queued step is not started later, an Issue step is not written and a Done Task's Worktree is not removed when its cancelled step stops, so leave it on. |
| `CDECK_RUN_OBSERVER_INTERVAL_SECONDS` | `1` | Above 0, at most 3600 | The pause between two of those looks. |

### Kinds, Areas and Tracks

A Task's Assessment is a Kind, an Effort (`trivial`, `small` or `large`) and the Areas it touches.
Each Project has its own Kinds (the built-in `technical` and `human`, and any you add, such as
`design`, each with what it is for), its own Areas, and its own ordered list of Tracks, rules that
say which Workflow each kind of Assessment runs. All three are in Edit project (Kinds, Areas and
Tracks sections, on the phone too). See [Tracks](workflows/tracks.md).

### Backends

Unlike the settings above, Backends are set in cdeck's Settings page (Backends), saved at once and read by every browser, with no restart. A Backend is a named model server on this machine or another, such as [Ollama](https://ollama.com), that a [Model step](workflows/spec.md) may run on instead of Claude (ADR-0028).

| Field | Default | What it is |
| --- | --- | --- |
| Name | none | What a Model step's `backend:` names. Letters, digits, `_` and `-`, starting with a letter, and not `claude`, `local-cap` or `activity-lines` (any case). |
| Address | none | The base URL, such as `http://localhost:11434`. It is never written in a Workflow file. |
| Model | none | The model the server runs, such as `gemma4:e4b`. |
| Context size | `16384` | The tokens of context the model is given. |

A Backend's form says **Unsaved changes** beside its buttons once you have changed a field, and leaving Settings then asks first; its **Cancel** doesn't. Once it is saved the form closes, and **Saved** stands beside the Backend's name in the list, as beside [every other change](sessions.md#settings) on the page.

Renaming or removing a Backend makes the Workflow files that name it invalid. The page also holds the cap on local Attempts at once (default `1`, as this machine's CPU is the limit), a whole number from 1 that is saved as you leave its field or press Enter. The cap counts only Attempts on local Backends; the Claude Agent step limit, Read-only step limit and ceiling (`CDECK_AGENT_STEP_LIMIT`, `CDECK_READ_ONLY_STEP_LIMIT`, `CDECK_AGENT_STEP_CEILING`) are separate. Attempts on a Backend don't wait for the Plan limits.

**Activity lines** is a setting of the same section: Off, or the name of one of these Backends (Off by default, and Off again if that Backend is removed). Set to a Backend, cdeck asks it, directly and never on Claude, for a one-line summary of what each running Agent step is doing, shown on the [Run page and the Desk](workflows/using.md#activity-lines). It uses that Backend's model and context size, so what the Agent says and does goes to that Backend. A round counts against the local cap above while it runs, and starts only when a place is free and no Model step on a local Backend is Queued, so it never makes one wait for long.

A local Attempt that fails is [followed once by one on Claude](workflows/spec.md#fall-back-to-claude), so a Backend that is down or too slow costs time and never a Run. An Assessment a local Backend gives [waits for your Dispatch](workflows/tracks.md) instead of beginning the next Run.

#### Running Ollama beside Sessions

Ollama on a CPU-only machine uses every core while it reads a prompt, and it shares those cores with your Sessions, the terminal and cdeck. Run the service at low priority so a local Attempt slows down before a Session does. With a systemd Ollama service, add an override (`sudo systemctl edit ollama`) and restart it:

```ini
[Service]
Nice=10
```

Keep the cap at `1`: a second local Attempt at once only halves the speed of each. Do not change anything else about the service for cdeck's sake; cdeck only needs the address and the model of the Backend. The reference [`triage-local.yaml`](workflows/README.md#triage-localyaml) expects a Backend named `local`, such as `gemma4:e4b`, with the default context size. The experiment behind it is in [Local models for triage](research/local-triage.md).

## The database

A database in a file is in SQLite's WAL mode with `synchronous=NORMAL` ([ADR-0085](adr/0085-the-database-is-in-wal-mode-and-a-commit-does-not-wait-for-the-disk.md)), so that saving doesn't wait for the disk, and reading and saving don't block each other. What does wait for the disk, copying the saved changes into the database file, is done every 5 seconds apart from your requests. A database from before is switched when cdeck first opens it. A power cut or a crash of the machine can undo what was saved just before it, but doesn't damage the database; a crash or stop of cdeck alone loses nothing.

Beside the database file, SQLite keeps two files named after it, ending in `-wal` and `-shm`. The `-wal` file can hold changes that are not yet in the database file, so don't copy the database file alone: use a backup. Keep the database on a disk of the machine, as WAL mode doesn't work on a network filesystem.

## Backups

The database holds specs, Notes and everything else you wrote in cdeck, so cdeck backs it up itself. When it starts, and then every ten minutes, it looks at its newest backup, and makes a new one if that is more than a day old or there is none. So a day cdeck was off, or a month, costs one backup at the next start, not a backlog. It keeps the newest 14 and removes the older ones.

A backup is a complete copy made with SQLite's online backup, so one taken while cdeck is writing opens and is whole. It is one file, with no `-wal` or `-shm` beside it. It is written under a temporary name and renamed when finished, so a half-written file is never taken for a backup, and a leftover one is removed at the next backup. The files are named `cdeck-backup-YYYYMMDDTHHMMSSZ.db` (UTC) and go in `backups`, beside the database file, or in `CDECK_BACKUP_DIR`. Only files of that name are ever removed; anything else you keep in the folder is left alone. A database that is not a file, such as one in memory, is not backed up.

A backup that fails, for a full disk or a folder that can't be written, shows as a banner at the top of cdeck's pages with the reason, until a later backup succeeds. cdeck goes on working and tries again at the next look. After a restart the banner comes back only if a backup fails again.

[Renumber](board.md#renumber) makes a backup of its own before it changes anything, in the same folder, named `cdeck-before-renumber-<Project id>-<time>.db`. The daily backups never remove it: it stays until you delete it.

### Restoring a backup

1. Stop cdeck. Running Sessions keep going in tmux.
2. Move the current database file (the one `CDECK_DATABASE_URL` names) and its `-wal` and `-shm` files, if any, out of the way.
3. Copy the backup to where the database was, under its name (`cdeck.db` unless you set another).
4. Start cdeck. It brings an older database up to date when it starts.

Changes made after the backup was taken are lost.

## Under systemd

By default (`KillMode=control-group`), stopping a service also kills a tmux server that the service started, and every Session with it. To keep Sessions alive when cdeck stops or restarts, set this in the unit:

```ini
[Service]
KillMode=process
```

Sessions can inherit cdeck's environment. In `ExecStart`, run the virtualenv's `backend/.venv/bin/cdeck` rather than `uv run cdeck`, which would put that virtualenv on their `PATH`. Put `CDECK_*` settings in `backend/.env`, with `backend/` as the `WorkingDirectory`, rather than in `Environment=` or `EnvironmentFile=`.

Also check the unit's `PATH` (it often lacks `~/.local/bin`, where `claude` may live), and don't set `PrivateTmp=true`: cdeck and the tmux server must see the same temporary directory.

## Security

cdeck is for one user and has no login. Its terminal endpoints are effectively a shell on this machine. Bind to localhost or a Tailscale address only, and never expose the app publicly.
