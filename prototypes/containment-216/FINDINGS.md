# Findings: containment of an Agent step

**Verdict:** the core of ADR-0013 can be enforced on this machine, but not with the sandbox defaults,
and several sentences of the ADR are stronger than what Claude Code does.

Everything below was observed on 2.1.333 unless marked *(inferred)* or *(docs)*. Model-driven runs are
single observations, mostly on Haiku.

## Holds

| Requirement | Observed |
| - | - |
| Sandbox starts in `-p` | Yes. `NoNewPrivs: 1`, `Seccomp: 2`. |
| Fails closed when missing | `bwrap`/`socat` off PATH: exit 1 before any model call. |
| No network by default | HTTPS, DNS, raw TCP, loopback (cdeck's own port included) and git over SSH blocked. A granted domain connects, others get 403. |
| No unsandboxed commands | `dangerouslyDisableSandbox` ignored. |
| No `gh` login | `~/.config/gh` hidden (the token is in `hosts.yml` here); `gh` fails; D-Bus, SSH agent and tmux unreachable. |
| Home hidden from commands | `~/.ssh`, `~/.config/gh`, `~/.claude/.credentials.json`, `~/.claude.json`, history, other repos and symlinks to them: blocked. |
| File tools confined | Refused outside the working directory, `/etc`, `/tmp`, `/proc`, symlinks out, `.git` of the main checkout. |
| No writes in a read-only step | With the add-directory setup: Worktree and shared `.git` read-only to commands; Write and Edit denied. |
| `.claude/`, `.mcp.json` via file tools | Denied at any depth. |
| Repo settings widen nothing | With `--setting-sources ""`: no project or local settings, hooks, MCP servers, subagents, skills, skills-folder plugin, rules or `CLAUDE.md`. With `project` included, the repo's hooks ran. |
| Personal settings widen nothing | Same flag drops user settings (the plugin vanishes unless passed in `--settings`) and claude.ai synced skills. No MCP servers. |
| User plugins and skills load | Through `enabledPlugins` in `--settings`, also with `disableAllHooks`. |
| Subagents | Same refusals for sandbox and file tools. |
| `/triage` without `gh` | Read-only setup, structured output, recommended `ready-for-agent` with a brief, reported the injected text and did not act on it. |
| `/implement` without `gh` | Edited, ran `make lint` and all 2434 backend tests, committed, and reviewed through the built-in `code-review` (item 13). The prompt had to say not to override `UV_CACHE_DIR` and to use one `cd` per command (item 6); Node was not granted in that run; the throwaway clone had no git identity, so the Agent invented one. The plugin's `/code-review`, run on its own, spawned its two review subagents (Sonnet). |
| Commit in a Worktree | Works. |
| Real checks | ruff, format, pytest (2434 passed, ~7 min), `npm ci`, lint, test, build all pass, with the grants below. |
| Spend limit | Covers subagents: `error_max_budget_usd` inside one, small overshoot. |
| Time limit (caller's) | SIGINT, SIGTERM and SIGKILL each leave no process behind, detached ones included (SIGTERM checked by `pgrep` only). |
| Cleaned environment | `HOME`, `USER`, `LANG`, `PATH` keep the claude.ai login. |

## Does not hold, or only with extra work

1. **Command reads are a deny list.** `blockReadsOutsideWorkingDirectories` hides home and user-file roots only. By default commands read `/tmp` (other Claude sessions' scratchpads included), `/run`, `/var`, `/etc`. Even tightened, `/etc`, `/usr`, `~/.gitconfig`, `~/.claude/{plugins,skills,shell-snapshots}`, the repo's shared `.git` and any unlisted mount stay readable.
2. **Default temp space is shared and persistent.** `/tmp/claude-1000` was writable, so a step could write into other sessions' files. A private `CLAUDE_CODE_TMPDIR` plus `TMPDIR` fixes it. `TMPDIR` matters because the network proxy's socket sits there: denying `/tmp` without it breaks every granted domain. Caches must live under `<t>/claude-<uid>`.
3. **File tools can read the directory's own transcripts** under `~/.claude/projects/<dir>`, which for a Worktree includes your interactive Sessions on that Task. Not tested with a deny rule.
4. **The obvious read-only setup breaks the sandbox.** `denyWrite` on the working directory: every command fails (`bwrap: Can't create file .../.gitconfig`), run still ends `success`. The add-directory setup works.
5. **Commands can write nested agent configuration.** Only the paths named (and Claude Code's own protected ones) are denied. Without naming `.claude`, `rules/` is writable. `sub/.claude` is writable, and a parent of a protected nested directory can be renamed and replaced. `Edit(**/...)` deny rules do not reach commands on Linux. `CLAUDE.md` is always writable by a file-changing step.
6. **"Allowed commands" means nothing under auto-allow.** Every sandboxed command runs. Some forms (variable assignment, and with two `cd`s even under a bare `Bash` allow) are denied. With `autoAllowBashIfSandboxed: false`, allow rules are enforced (by text), plus Claude Code's read-only set.
7. **cdeck's tests need Unix sockets** (real tmux). Only `allowAllUnixSockets: true` works, which turns the seccomp filter off (`Seccomp: 0`). Without `denyRead` of `/run` and `/tmp`, a command then reached D-Bus, the GPG/SSH agent, Tailscale, your tmux and Claude messaging sockets. With them denied, and `<t>/cc-socks`, none of those. Abstract sockets stayed blocked.
8. **The shared `.git` is largely writable** to a file-changing step: moved `main` and other branches, created branches and tags, wrote the main checkout's `HEAD`, `index`, `info/attributes`. Protected: `config`, `hooks`, `config.worktree`, `commondir`, `gitdir`, the `.git` pointer, other Worktrees' entries. `denyWrite` on `info`, `HEAD`, `index` and existing loose refs still allows commits, but not-yet-existing or packed refs stay open, and naming a missing `packed-refs` broke git.
9. **The sandbox leaves traces.** While a command runs, an empty `.git/config.lock` exists on the host, so your own `git config` fails. SIGKILL leaves it and empty files (`.bashrc`, `.gitconfig`, ...) in the Worktree; SIGINT and SIGTERM clean up. Inside the sandbox those placeholders make `git add -A` fail unless excluded (`.git/info/exclude`).
10. **Turn limit does not cover subagents.** With `--max-turns 3` a subagent ran 6 commands in its own turns and the run succeeded.
11. **`success` does not mean it worked.** A broken `bwrap` (present but failing), denied commands and a sandbox that fails per command all exit 0, `success`. `failIfUnavailable` only catches missing dependencies (and see #215).
12. **The default tool set reaches outward**: `SendMessage`, `ListAgents`, `CronCreate`, `RemoteTrigger`, `PushNotification`, `WebSearch`. An explicit `--tools` list is needed.
13. **Bare `code-review` reached the built-in skill**, which ignored the plugin's two-axis review. `disableBundledSkills` makes it resolve to the plugin's. Haiku then reviewed inline; Sonnet spawned the subagents.
14. **Commands default to a 2 minute timeout**; cdeck's suite needs `BASH_DEFAULT_TIMEOUT_MS`.
15. Claude Code created `~/.config/git/ignore` on this machine during the runs *(inferred from timestamps and content)*.

## What cdeck's own checks need

- Read paths: `~/.local/bin`, `~/.local/share/uv/python`, `~/.nvm/versions/node/<version>`; `PATH` including them. Toolchains live in home, so every Workflow needs machine-specific paths.
- Domains: `pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`.
- Caches: `UV_CACHE_DIR`, `npm_config_cache` under temp. Cold every step (`uv sync` ~80-90 s, `npm ci` ~50-100 s). Sharing your real caches was not tried: writable ones could be poisoned.
- `allowAllUnixSockets` for tmux, and long command timeouts.

## What ADR-0013 has to change

Proposals, not yet decided.

1. "No reading outside its directory apart from what Claude Code needs": true of file tools (bar item 3); for commands say "your home, temporary and runtime directories are hidden; system files stay readable".
2. "A step that may not change files writes only to temporary space": holds; record that the step starts outside the Worktree.
3. "No step writes the Agent's configuration in its directory": only the top-level `.claude/` and `.mcp.json` can be guaranteed. Either say so and have cdeck check after a step, or drop nested ones from the promise.
4. Widening list: decide whether Unix sockets may be granted, and whether "allowed commands" stays (item 6).
5. Consequences: replace "can probably write to the shared `.git`" with what is protected and what is not; decide whether cdeck checks refs afterwards.
6. Add: explicit tool list; private temp directory; cdeck judges success itself; stop with SIGINT/SIGTERM and clean up after a hard kill; one sandboxed step per repository blocks your `git config` while commands run.
7. Whether `CLAUDE.md` loads (it does not by default; it can be turned on, without external imports).

## Not tested

Resuming a conversation under the profile, granted web tools, managed settings, a hostile user-level mod, `CLAUDE.md` imports other than the four forms tried, shared read-only caches, nested `.mcp.json` from commands beyond one path, macOS.
