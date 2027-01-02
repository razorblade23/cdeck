# cdeck

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776ab.svg)
![Node 24+](https://img.shields.io/badge/node-24%2B-5fa04e.svg)
![Linux and WSL2](https://img.shields.io/badge/runs%20on-Linux%20%7C%20WSL2-555.svg)

A self-hosted personal kanban board that runs a [Claude Code](https://claude.com/claude-code) Session behind each Task. It lives on your own dev machine, is built for a single user, and can be reached from your other devices over Tailscale.

It is for staying focused across several Projects: the Board makes the next Task obvious, limits how much is in progress at once, and shows which Session is waiting on you.

**[Read the documentation](https://razorblade23.github.io/cdeck/)**: [get started](https://razorblade23.github.io/cdeck/get-started/), [how it fits together](https://razorblade23.github.io/cdeck/how-it-fits-together/) and the [tutorial](https://razorblade23.github.io/cdeck/tutorial/).

**The idea in one line:** every Card can get its own git worktree and its own Claude Code Session in tmux, Workflows run their Agents inside an `srt` Sandbox, and you reach all of it from your laptop or phone over Tailscale.

<p align="center">
  <img src="docs/images/board.png" alt="The Board of a Project: one Task in Now, and Next, Later and Done below it" width="74%">
  &nbsp;
  <img src="docs/images/board-phone.png" alt="The same Board in the phone layout" width="22%">
</p>

> **Security:** cdeck has no login, and its terminal is effectively a shell on your machine. Bind it to localhost or a Tailscale address only, and never expose it publicly.

Capitalised words such as Task, Project, Session, Run, Workflow and Desk are cdeck's own terms, defined in [`GLOSSARY.md`](GLOSSARY.md).

## What it does

### Board and context

- **A small board.** Now, Next, Later and Done for each Project. Now is shared by all Projects and holds two Tasks at most by default ([configurable](docs/setup.md#settings)), so only a little is in progress at once. A new Task can take [files](docs/board.md#adding-a-task) with it.
- **See what is holding things up.** The [Blocked view](docs/board.md#the-blocked-view) maps a Project's blocked Tasks and what blocks them, and shows where to begin.
- **GitHub Issues.** Syncs a Project's Issues onto its Board and shows their comments.
- **Ideas.** Capture one in seconds without leaving what you are doing, and sort it later.
- **Pick up where you left off** with automatic [Handoff notes](https://razorblade23.github.io/cdeck/sessions/start/#stop-and-resume-later) and a [Focus view](https://razorblade23.github.io/cdeck/sessions/focus-view/) of the current Task.

### Sessions and the terminal

- **Claude Code per Task.** [Start, stop and resume a Session](https://razorblade23.github.io/cdeck/sessions/start/) from a Card, [open one with no prompt](https://razorblade23.github.io/cdeck/sessions/start/#begin-with-an-empty-prompt) for a Task made on the spot, or attach to it with `tmux`. [Choose the model](https://razorblade23.github.io/cdeck/sessions/start/#choose-the-model-and-the-agent) when you start a Session or a Workflow.
- **Continue fresh.** When the Agent's context fills up, one press has it [write a handoff, clears the conversation and goes on](https://razorblade23.github.io/cdeck/sessions/start/#continue-fresh-when-the-context-fills-up) in the same Session. Claude Code only.
- **The real terminal in your browser**, with [image and file uploads](https://razorblade23.github.io/cdeck/sessions/terminal/#send-images-and-files) and a read-only mode.
- **Several Tasks at once** in one Project, each in its own [git worktree](https://razorblade23.github.io/cdeck/sessions/parallel/), from which you can [open a draft Pull request](docs/worktrees.md#opening-a-pull-request) and [merge it](docs/worktrees.md#merging-a-task), by your press or, if you allow it, by a Run.
- **Know when you are needed.** Each Session shows whether it is working, ready or needs input, and can [notify you](docs/notifications.md). The [Desk](docs/desk.md) lists every Session and Run waiting for you, across all Projects.
- **Phone friendly.** A [phone layout](docs/phone.md), installable to your home screen.

### Workflows and automation

- **Workflows.** Write once in a file which [Agent steps to run on a Task](https://razorblade23.github.io/cdeck/workflows/file/), such as triage and then implement, with Gates where you approve, and [create and edit it in the browser](https://razorblade23.github.io/cdeck/workflows/file/#make-one-in-cdeck) as a tree of Steps.
- **Sandboxed.** Every program of a Run, the Agent, its checks and its [MCP servers](docs/workflows/spec.md#mcp-servers-adr-0058), runs in a [Sandbox](docs/workflows/spec.md#the-sandbox-around-the-whole-agent-process-adr-0057) that reaches only what the Workflow file grants.
- **Triage and Tracks.** Triage [assesses a Task](https://razorblade23.github.io/cdeck/workflows/triage/) (its Kind, Effort and Areas) and each Project's [Tracks](https://razorblade23.github.io/cdeck/workflows/tracks/) say which Workflow runs for it. A [Priority](https://razorblade23.github.io/cdeck/workflows/run/#what-goes-first) on a Track or a Task says which waiting Run goes first. [Run Next](https://razorblade23.github.io/cdeck/workflows/run/#start-several-at-once) starts the whole Next Column with one confirmation, and a big Task can be [broken down](docs/workflows/breakdown.md) into Child Tasks whose Runs are combined into one branch.
- **Local models too.** A Model step can run on a [Backend](https://razorblade23.github.io/cdeck/steps/model/#running-it-on-a-local-model) such as Ollama instead of Claude, and falls back to Claude if it fails.
- **An issue tracker for your Agents.** A [`cdeck task`](docs/task-command.md) command lets an Agent in a Session create, read and finish Tasks, and [work through a Parent Task](https://razorblade23.github.io/cdeck/workflows/parent-task/), and `cdeck task guide` is the tracker document for a repository that tracks its work in cdeck, with GitHub Issues as one way work comes in.

## What it is not

- Not for teams: no multiple users, permissions or public hosting.
- Not a hosted tracker, and not a mirror of GitHub Issues. Issues come in by Sync, but a Task's Labels, Notes, Child Tasks and blockers are cdeck's own.
- Not a general project management tool: no sprints, estimates or reports.

## Requirements

- [uv](https://docs.astral.sh/uv/), which installs Python 3.12+ for you if needed
- Node 24+ with npm
- tmux
- Claude Code (`claude`), for Sessions; or Codex (`codex`, logged in), which [Start can run instead](docs/sessions.md#codex)
- The [GitHub CLI](https://cli.github.com/) (`gh`), logged in with `gh auth login`, for syncing Issues
- git 2.31 or newer, for worktrees; 2.38 or newer to see which Tasks' branches conflict
- For Workflows: Anthropic's [sandbox runtime](https://github.com/anthropic-experimental/sandbox-runtime) (`srt`, `npm install -g @anthropic-ai/sandbox-runtime@0.0.84`), with bubblewrap (`bwrap`), `socat` and ripgrep (`rg`) installed as executables on cdeck's `PATH`, not shell aliases or functions. Sessions work without them, but every Agent step fails. [Setup](docs/setup.md#requirements) has the details, including Ubuntu's AppArmor rule for bubblewrap.

## Run it

cdeck runs on Linux. On Windows it runs inside [WSL2](https://learn.microsoft.com/windows/wsl/install), as it needs tmux: open PowerShell as Administrator, run `wsl --install -d Ubuntu`, restart, and do everything below in the Ubuntu terminal. You then open cdeck from your Windows browser.

### With the setup wizard

[`scripts/setup-wizard.sh`](scripts/setup-wizard.sh) walks you through the whole setup, one step at a time: it checks what is already installed, offers to install what is missing (git, tmux, uv, Node, the Workflow Sandbox with `srt`, bubblewrap, `socat` and ripgrep, the GitHub CLI, Claude Code and, if you want it, Codex), checks that the Sandbox runs, logs you in, installs and builds cdeck, adds the skills the example Workflows use, writes `backend/.env`, and can set up Tailscale and a systemd service. It asks before each install and can be run again at any time. It works on a fresh machine with apt (Debian, Ubuntu, Ubuntu on WSL2), dnf, pacman or zypper; with none of those it tells you what to install by hand.

```sh
bash scripts/setup-wizard.sh
```

Run on its own, outside a checkout, it clones cdeck for you:

```sh
curl -fsSLO https://raw.githubusercontent.com/razorblade23/cdeck/main/scripts/setup-wizard.sh
bash setup-wizard.sh
```

### By hand

```sh
git clone https://github.com/razorblade23/cdeck.git
cd cdeck
make install        # backend dependencies with uv, frontend with npm
make serve          # builds the frontend, then serves everything on :8420
```

Then open <http://127.0.0.1:8420>. The database (`backend/cdeck.db`) is created on first start. Settings come from `CDECK_*` environment variables or `backend/.env`; the defaults work, and [`.env.example`](.env.example) lists the rest. Stop it with `Ctrl+C`: running Sessions keep going in tmux.

## First steps

1. **Create your first Project.** cdeck opens on that form. Give it a name and the absolute path of a checkout on this machine, such as `/home/you/code/my-app`. Add the GitHub repo as `owner/name` to have its open Issues synced into its Intake, from where you take them onto the Board; leave it empty for a Board of your own Tasks only.
2. **Add a Task.** On the Board (**Board** in the header), the **+** on a Column adds one. Synced Issues arrive in the Project's Intake by themselves within a few minutes, or at once with **Sync now**: open **Intake**, read one and press **Take on**.
3. **Start a Session.** Press **Start** on a Task's Card, which also moves it into **Now** (two Tasks at most by default, across all Projects). Claude Code opens in a terminal in your browser, in the Project's directory, with the Task as its prompt. You can also join it from any shell with the `tmux attach` command the Task shows.
4. **Get back to it later.** The **Desk** lists every Session that is waiting for you. When a Session ends, its Task keeps a [Handoff note](https://razorblade23.github.io/cdeck/sessions/start/#stop-and-resume-later), and **Resume** continues the conversation.

From there: turn on [Parallel Sessions](https://razorblade23.github.io/cdeck/sessions/parallel/) to work on several Tasks of one Project at once, each in its own git worktree, and set up [Notifications](docs/notifications.md). [Workflows](https://razorblade23.github.io/cdeck/workflows/file/) run Agent steps on a Task for you; they need [a little more setup](https://razorblade23.github.io/cdeck/get-started/#before-your-first-workflow).

To reach it from your phone or another machine, use [`tailscale serve`](docs/setup.md#over-tailscale-with-https), never `tailscale funnel`. To keep it running, see [running it under systemd](docs/setup.md#under-systemd).

## Development

The backend (`backend/`) is FastAPI with SQLModel and SQLite. The frontend (`frontend/`) is Vite, React and TypeScript with TanStack Query. In production FastAPI serves the built frontend, so the whole app is one process.

```sh
make install
make dev-backend    # terminal 1: API on http://127.0.0.1:8420
make dev-frontend   # terminal 2: UI on http://127.0.0.1:5173 (proxies /api, /ws)
```

After changing API endpoints, regenerate the frontend types while the backend is running:

```sh
make gen-api
```

To look at a worktree's cdeck without touching your own, run `scripts/preview.sh`: it starts a throwaway one with sample data, runs the commands you give it and stops it. The head of the script says how.

Lint and test:

```sh
make lint
make test           # the backend's fast tests, and the frontend's
make test-full      # all tests: run once before a Pull request
```

`make test-full` includes the [browser tests](docs/testing.md#browser-tests), which need tmux and the Chromium that `make install` downloads.

[Testing](docs/testing.md) says what sets the fast tests apart, and how runs of the others take turns.

## Documentation

The [public docs](https://razorblade23.github.io/cdeck/) show how to use cdeck; [`docs/`](docs/README.md) is the detailed reference for how it behaves and works. Terms such as Task, Session and Handoff note are defined in [`GLOSSARY.md`](GLOSSARY.md). What changed, Pull request by Pull request, is in the [`CHANGELOG`](CHANGELOG.md).

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Report a security problem privately, as [`SECURITY.md`](SECURITY.md) says, not in a public Issue.

## License

[MIT](LICENSE)
