# cdeck owns one Sandbox for the programs of a Run

Status: accepted. Built: Verify commands for both Agents (T-819, T-822), `IP:port` Grants (T-823) and a Claude Code and a Codex step run whole (T-821, T-824). MCP servers are built for Claude Code steps (T-816) and Codex steps (T-831). Amends ADR-0013, ADR-0019 and ADR-0052. Amended by its T-1022 addendum: on Linux a Claude Code step writes only `~/.claude`, not `~/.claude.json`.

A Run starts programs that cdeck treats as untrusted: the Agent of each Agent step, its Verify commands, and the MCP servers of T-816. Until now each was contained by a boundary cdeck doesn't own, with a translation of the Grants of its own: Claude Code's sandbox for its shell commands only, Codex's own sandbox around the whole Codex process, `srt` for a Claude Code step's Verify commands and `codex sandbox` for a Codex step's (ADR-0052). Neither Agent contains the stdio MCP servers it starts. Every new Agent would bring another sandbox adapter and another translation.

So cdeck has one **Sandbox**, behind one interface in a package of its own, `cdeck.sandbox`, beside `cdeck.agents`. It is given a program (argv, environment, directory) and what that program may reach, and gives back the program wrapped so that it runs contained. Like an adapter's builder, the code that wraps imports only the standard library, so that the supervisor can load it by path (ADR-0019). The supervisor wraps the argv the builder returns; the Verify code and the MCP code call the Sandbox themselves. One **Sandbox backend** provides it at first, built on `srt` (Anthropic's sandbox runtime, and with it `bwrap`); there is no setting to choose another. Containers as a second backend were turned down (T-818, see the last addendum).

**Reach.** The Sandbox takes from Grants what is about reach: `domains`, `read` and `unix_sockets`, together with what cdeck adds itself: the directory and whether it may be written, the shared `.git`, the Task's files (ADR-0041), the protected configuration paths and the denied credential and runtime paths of ADR-0013. `web_tools` stays the Agent's, as a tool it offers, and `command_minutes` stays with whoever runs the command. The Workflow file doesn't change. Each MCP server has Grants of its own, apart from its step's, and nothing else.

**What an Agent needs is not a Grant.** An adapter no longer turns Grants into its Agent's profile. It declares what its Agent's process needs to run: its program, its login and state paths, its API domains. The Sandbox adds those to the Agent's process only. No Grant can name them, and Verify commands and MCP servers never get them.

**The login stays out of the commands' reach.** To wrap the whole Agent process, its login must be inside the Sandbox. The Agent's own sandbox therefore stays on inside cdeck's, for its shell commands, with one fixed profile per Agent that the adapter supplies: what the outer Sandbox allows, less the login. It translates no Grant. This needs the outer Sandbox to allow nested user namespaces, which `srt` says weakens its write denies.

**Failing.** Nothing runs uncontained, and nothing falls back. A Sandbox that can't start fails what it was to run: an Agent step as `sandbox_unavailable`, its Verify commands as `verify_unavailable`, a step whose MCP server can't be contained as `mcp_unavailable`. The message names what is missing. Nothing is checked in advance at Dispatch.

**Reaching a container.** Under `srt` a program's only way out is its proxy, and its `NO_PROXY` lists the private ranges, so a client that honours it gets no connection to a container's address at all. A `domains` Grant may name an `IP:port`; cdeck narrows `NO_PROXY` to loopback, and the container's address is fixed by your compose file. A container can't be reached by name (T-818).

**Order.** Verify commands and MCP servers go through the Sandbox first: that is mostly a move, and T-816 waits on nothing else. While Agent steps are not yet wrapped, an MCP server's command, as written into the Agent's MCP configuration, is already wrapped by the Sandbox. A throwaway prototype then tries the whole Agent process, for both Agents, before Agent steps go through the Sandbox. Until they do, each Agent's own sandbox stays behind the seam, given by its adapter, as before.

Model steps (ADR-0028) run no program of the Run, and Sessions run with your own settings: neither goes through the Sandbox.

## Amendments

- **ADR-0013.** *Built (T-821, T-824).* An Agent step's boundary is cdeck's Sandbox, around the whole Agent process. The Agent's own sandbox remains, inside it, only to keep the login from the step's commands.
- **ADR-0019.** *Built (T-821, T-824).* The sandbox and profile are no longer the adapter's. The adapter declares its Agent's needs and the fixed inner profile; the supervisor wraps the command.
- **ADR-0052.** *Built (T-819, T-822).* Verify commands run in cdeck's Sandbox, with the step's Grants, whatever the step's Agent. `codex sandbox` is no longer used, and `srt` is needed for Codex steps' Verify commands too.

## Considered Options

- **A sandbox adapter for each Agent** (as before): no shared code, but a translation of Grants for every Agent, and none for MCP servers.
- **Only one description of reach, each Agent's own sandbox enforcing it**: less to build, but still a translation per Agent, the Claude Code process still uncontained, and MCP servers left to cdeck all the same.
- **Switching each Agent's own sandbox off inside cdeck's**: one layer, no nesting, but the step's commands could read the Agent's login and send it out over any domain granted.
- **A proxy of cdeck's that adds the login to the Agent's API calls**, so no login enters the Sandbox: the strongest, but much more to build, and it is unclear that a subscription login can be used so.
- **A bubblewrap profile of cdeck's own**: ADR-0052 already turned it down for the proxy and seccomp filter it needs.
- **Choosing a backend per Project now**: there is only one backend, and T-818 turned down a second.

## Consequences

- **The outer layer of an Agent step is weaker than a full-strength `srt`.** It allows nested user namespaces, which turns off `srt`'s namespace filter, and for Claude Code also all Unix sockets, which turns off its Unix-socket filter for the Claude Code process itself (its commands keep the Agent's own sandbox's filter). The Agent's own sandbox stays on inside, so a step's commands keep the protection they had; only the outer layer is weaker. The prototype could not break a write deny, which is not proof that none can be broken. The user accepted this and asked for whole-process wrapping to be built (T-817 Note 152).
- `srt`, before version 1, becomes needed for every Run with a Verify command or an MCP server, and later for every Agent step. Its version is pinned in `docs/setup.md` and nothing checks it at run time; a broken one shows as the failures above.
- Allowing nested user namespaces weakens `srt`'s write denies by an amount the prototype has to measure. If nesting doesn't work, or weakens too much, Agent steps stay behind their own sandbox until a container backend, and the rule that commands can't read the login stands.
- The step's commands can reach the Agent's API domains, without a token.
- `srt` cannot filter Unix sockets by path on Linux: a `unix_sockets` Grant opens them all, as ADR-0013 already says.
- A program ended by SIGINT or SIGTERM makes `srt` exit 0, so an exit code alone doesn't say how a wrapped program ended.
- How an MCP server starts once Agent steps are wrapped, inside the Agent's Sandbox or by cdeck outside it and bridged to it, is left to the prototype. The interface, a command to wrap with its Grants, is the same either way.
- What `srt` does was read from its source and documentation at version 0.0.84, not run: whole-process wrapping, nesting and reaching a Docker container are untried.

## Addendum: what the prototype found (T-820)

Tried on one machine (Ubuntu, Linux 7.0, `kernel.apparmor_restrict_unprivileged_userns=1`) with `srt` 0.0.84, Claude Code 2.1.353 and Codex CLI 0.174.0, bubblewrap and `socat` from the distribution, Docker 29.10.1. Real Agents were called a handful of times with a prompt that ran `echo` or a short script, each Agent with a copy of its login kept in a scratch directory, never the real one; the copies are deleted. The prototype is throwaway and is not merged.

**The decision stands: Agent steps go through the Sandbox.** Nesting works for both Agents. Two things in the decisions need to change in the build, and four open points are listed at the end.

### 1. Do both Agents run inside `srt`, with their own sandbox on inside it?

Yes, for both, and only with `allowNestedUserNamespaces: true` on the outer layer.

- **Claude Code.** `claude -p` under `srt`, with its own sandbox enabled and `failIfUnavailable`, ran a shell command. Without the nesting flag its sandbox failed with `bwrap: Creating new namespace failed ... (ENOSPC)`. With the flag but without `allowAllUnixSockets` it failed with `listen EPERM` on its own `srt-mux-*.sock`: the outer seccomp filter refuses creating a Unix socket, and Claude Code's own sandbox listens on one. So the Claude Code process needs **both** `allowNestedUserNamespaces` and `allowAllUnixSockets` on the outer layer. Neither is a Grant of the Workflow file: they belong to the Agent's declared needs.
- **Codex.** `codex exec` under `srt` with the flag ran a shell command in its own sandbox (`hi-from-codex`, exit 0). Without the flag Codex failed at start (`bwrap: No permissions to create a new namespace`). It needed no Unix sockets.
- **Both** need a temporary directory that is not `srt`'s. `srt` sets `TMPDIR=/tmp/claude` inside, which is read only there: Claude Code fails with `EROFS: mkdir '/tmp/claude'` (set `CLAUDE_CODE_TMPDIR`), and Codex's sandbox helper panics on the missing `/tmp/claude` (set `TMPDIR`). Both are set after `srt`, on the program (`srt ... -- env TMPDIR=... program`), because `srt` overwrites `TMPDIR`, `NO_PROXY` and `no_proxy` it is given from outside.

### 2. Can a command read the Agent's login with a fixed inner profile?

No, for both, with a caveat for Claude Code. The checks used `test -r`, `wc -c` and the error only; no content was shown. The real `~/.claude`, `~/.claude.json` and `~/.codex` were never readable from inside, as the outer layer denies the home directory.

- **Codex.** The inner profile (`:minimal` read, `:tmpdir` and the working directory write, the Codex program's `vendor` directory read, `CODEX_HOME` denied) hid the login: opening `auth.json` gave `Permission denied`, and Claude Code's login was not visible at all. The `vendor` directory must be in the profile, or the inner `bwrap` can't start Codex's own helper (`execvp ... No such file`).
- **Claude Code.** `sandbox.filesystem.denyRead` with `~/.claude`, `~/.claude.json` and `~/.codex` hid them: `.credentials.json` was missing, `~/.claude` and `~/.codex` came up empty, and `~/.claude.json` gave `Permission denied`. **The same list written as absolute paths under `/tmp` did not hide them** (the files stayed readable). In Claude Code settings a path may be read relative to the settings, and `~/` worked, so the adapter's inner profile must name the login with `~/` (as `CREDENTIAL_PATHS` does) and a test of the real thing must check it, not trust the setting. A denied file reads as `test -r` yes and empty or `Permission denied`, so a check must use `wc -c` or the open, as above.
- The inner network is the reverse of Grant-free. A Claude Code inner profile with no `allowedDomains` leaves its commands no network at all (its proxy blocks every host); Codex with `network.enabled=false` the same. To keep the Grants meaning the same for commands, the inner Claude Code profile must allow `"*"`, so that the outer Sandbox's allowlist alone decides, and this worked: a domain granted on the outer layer (`example.com`) was reached from a command, one not granted was not. For Codex it did not: with `network_proxy` and `domains={"*"="allow"}` the one try gave no answer for a public host (the command was cut short), and a private address was refused by Codex's own proxy (`403`, "local/private network addresses are blocked by the sandbox policy"). **Not settled for Codex: a Codex step's commands may get no network, or none to a container, through the inner profile. Needs a second try in T-821.**

### 3. How much does nesting weaken `srt`'s write denies?

`srt` says that with the flag its `denyWrite` and mandatory denies "do not hold" against a command. What was measured, with `denyWrite` on a directory and a file, once without the flag and once with it (and once with it and `allowAllUnixSockets`):

- Without the flag every user-namespace route (`unshare -Urm`, nested `bwrap`) failed with `Operation not permitted`.
- With it, `unshare -Urm` works, and a process there can mount a `tmpfs`. Remounting the denied directory read-write, unmounting it, and a nested `bwrap` binding the root or the working directory or its parent all still gave a read-only file system on the denied paths. Plain writes to them failed. **I found no way to write a denied path, so the deny held against every route I tried. That is not proof that it holds**: `srt` has switched off the namespace filter that is meant to keep it, and the kernel here locks the inherited mounts, which is what stopped me. Treat the protected paths (`.claude/`, `.mcp.json`, `.codex/`, `.agents/`) as protected against the Agent's tools and the commands of a step that are not out to evade it, not against a hostile command. The Agent's inner sandbox (Claude Code's, Codex's) still keeps its commands from the same paths as before, and that is the layer that now holds them.
- With `allowAllUnixSockets` the seccomp filter that blocks Unix sockets is off too: a Claude Code step's own commands are covered by its inner sandbox's filter, as the check showed (`socket(AF_UNIX)` refused), but its process is not.
- Verify commands and MCP servers don't need the flag, and don't get it.

### 4. A real container through a `domains` Grant

Yes, under a single `srt`, as ADR decision 11 says. A throwaway container (Python `http.server`, a bridge address `172.17.0.2:8099`) was reached with `domains: ["172.17.0.2:8099"]`:

- Default `NO_PROXY` (which `srt` sets to loopback plus `10/8`, `172.16/12`, `192.168/16`): no connection.
- `NO_PROXY=localhost,127.0.0.1` set on the command: `200`. Another port on the same address, the bridge gateway `172.17.0.1:8099`, a public host not granted (`403` from the proxy), and a direct connection (`--noproxy "*"`) all failed. Python's `urllib` also worked.
- **`srt` overwrites a `NO_PROXY` given from outside.** It has to be set after `srt`, as in `srt ... -- env NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 program`.
- **Inside a wrapped Claude Code step it works only part way.** With the process's `NO_PROXY` narrowed that way and the outer layer granting the address, a command reached the container only if the command narrowed `NO_PROXY` itself (`200`); a plain `curl` got nothing. Claude Code's inner sandbox sets the full `NO_PROXY` for its commands, and neither the process's environment nor the `env` of its settings changes it. With the process's `NO_PROXY` left at `srt`'s value the inner proxy answered `502`. **So for an Agent step a container is reached only by a command that sets `NO_PROXY` itself.** For Verify commands and MCP servers (one `srt`) the `env` prefix is enough. For Codex a private address is refused by its own proxy, as in 2.
- Reaching it by name (T-818) was not tried.

### 5. MCP servers once the Agent is wrapped

**Nested works: the Agent starts the server already wrapped, and the wrapped server runs inside the Agent's Sandbox.** Claude Code, started under the outer `srt` with the flag, ran a stdio MCP server whose command was `node srt --settings <its own> -- python3 server.py` (an `srt` inside the outer one), and called its tool. The server had its own reach: it could not write the working directory, and could not read the Agent's login (`cred_readable: false`) once its settings denied it. For this the outer layer must let the server's `node`, the `srt` package and its `rg` be read, as the Agent process's own do. That makes the Agent-side configuration as ADR decision 14 had it (the Agent launches servers already wrapped), and it is the one to build. "Started by cdeck outside and bridged" was **not tried**: a stdio server has no socket to bridge, so it would need a bridge of cdeck's own, which nesting makes unnecessary. A server started this way for Codex was **not tried**; Codex starts its MCP servers outside its own shell sandbox, and the same `srt` inside `srt` worked, so it should work the same, but that is a guess.

### 6. What each Agent's process needs the adapter to declare

What the adapter declares for the **outer** layer (the Agent process only; never a Verify command or MCP server). Paths are read unless written.

| | Claude Code | Codex |
| --- | --- | --- |
| Always | `allowNestedUserNamespaces` | `allowNestedUserNamespaces` |
| Unix sockets | `allowAllUnixSockets` (its inner sandbox listens on one) | not needed |
| Read | the Claude Code install (`~/.local/share/claude`); the home it uses | the Codex package and its `vendor` directory; Node's install (its launcher is a script); the home it uses |
| Write | `~/.claude`, `~/.claude.json` and its lock file (the login and state), a private temporary directory | `CODEX_HOME` (login and state), a private temporary directory |
| Environment | `HOME`, `PATH`, `CLAUDE_CODE_TMPDIR`, `TMPDIR` (set after `srt`, in an `env` prefix) | `HOME`, `PATH`, `CODEX_HOME`, `TMPDIR` (the same) |
| Domains | `api.anthropic.com` (`*.anthropic.com` was used; the least that works was not found) | `chatgpt.com` and `api.openai.com` (`*.chatgpt.com`, `*.openai.com` were used; the same) |

What the adapter supplies for the **inner** profile:

- **Claude Code:** `sandbox.enabled`, `failIfUnavailable`, `allowUnsandboxedCommands: false`; `filesystem.denyRead` with `~/.claude`, `~/.claude.json` and `~/.codex` written with `~/` (see 2); network `allowedDomains: ["*"]` so that the outer allowlist decides; the working directory and temporary directory read and written. `ripgrep` is not on `PATH` here (it is a shell function of Claude Code): `srt` needs a real `rg`, and a wrapper that runs the Claude Code binary as `rg` served for the prototype. The adapter, and `docs/setup.md`, must say where `rg` comes from.
- **Codex:** `:minimal` read, `:tmpdir` write, the working directory write, the `vendor` directory read, and `CODEX_HOME` denied; `default_permissions` named to that profile. Network: see 2, not settled.

The outer layer also needs the `srt` package, `node`, and `rg` readable and findable, whichever program it wraps.

### Open and not tried

- Codex step commands' network through the inner profile (2); to settle in T-821.
- The least domain list of each Agent; wildcards were used.
- An MCP server bridged from outside (5). (A Codex step's MCP server was tried in T-831, ADR-0058.)
- Running a whole Workflow step through cdeck's supervisor with this wrapping; the prototype called the Agents by hand.
- A hostile command trying to write a protected path with the flag on (3).

### What changes in the decisions

- **Decision 10's inner profile is not Grant-free for the network.** Claude Code needs `"*"` in it and Codex may need a rule of its own, or its commands have no network whatever the Grants say. No Grant is translated: the outer Sandbox still decides. Say it so in T-821.
- **Decision 11 holds for Verify commands and MCP servers; for an Agent step's commands a container needs the command to narrow `NO_PROXY` itself.** The step's Grants for a container don't fail, but the command must be written for it.
- **Consequences: the outer layer of an Agent step also turns off `srt`'s Unix-socket filter (Claude Code) and its namespace filter (both).** Not a change of the decisions, but a larger weakening than the text above names.
- Nothing contradicts that Agent steps stay on the stopgap until T-821 is ready; nesting works, so they need not wait for T-818.

## Addendum: a Codex step run whole (T-824)

Built against Codex CLI 0.174.0 and `srt` 0.0.84, and tried with real `codex exec` calls (one tiny prompt each, a copy of the login in a scratch directory, deleted after). It settles the point T-820 left open.

- **The inner network rule is `permissions.cdeck.network.enabled=true` with no `network_proxy` and no domains.** Codex's own proxy is not used. Its commands then inherit the Sandbox's proxy variables, and the Sandbox's allowlist alone decides: a command reached a granted public domain (`example.com`, `200`) and not an ungranted one (`example.org`, no answer). No Grant is translated. This is better than Claude Code's `"*"` rule in one respect (below).
- **A granted container `IP:port` is reached by a plain `curl` from a Codex step's command**, and no `NO_PROXY` of its own is needed: cdeck narrows the process's `NO_PROXY` after `srt`, and Codex's commands inherit it. Tried with a Python server on the Docker bridge address: the granted port answered `200`, another port at the same address `403` and a direct connection (`--noproxy "*"`) none. (Claude Code's inner sandbox still resets `NO_PROXY`; see 4.)
- **The inner filesystem is fixed too:** `/` is read (the outer Sandbox decides what exists), `:tmpdir` and the working directory as the step's intent says, and the Codex home denied. With `/` read, a path the outer Sandbox granted was readable from a command and the login was `Permission denied`. It replaces `:minimal` plus a read entry per Grant, which would have translated them.
- **Codex's process needs one file of the Attempt's directory writable:** `-o` writes its last message there, and the Sandbox would otherwise make the Attempt's directory read-only to it. The builder creates the file and the adapter declares it as writable, nothing else of the directory.
- The least domain list worked: `chatgpt.com` and `api.openai.com`, no wildcard.
- The heavy test `test_a_command_the_wrapped_codex_runs_cannot_read_the_login` runs a real `codex exec` in the Sandbox: its command printed the end marker, the login was `Permission denied` and the marker file beside it never appeared.

## Addendum: no read block in Claude Code's inner profile (T-893)

The inner Claude Code profile has no `permissions.blockReadsOutsideWorkingDirectories`. It hid every path outside the working directories from a step's commands, the `read` Grants among them, so `uv`, `node` and Python under the home were "command not found". The outer Sandbox decides what a command reaches and the inner `denyRead` keeps the login out. The Read tool stays limited to the working directories by `dontAsk` mode. `blockWritesOutsideWorkingDirectories` stays.

## Addendum: the inner profile follows the `unix_sockets` Grant (T-897)

Claude Code's inner profile sets `sandbox.network.allowAllUnixSockets` when, and only when, the step's Grants give `unix_sockets`. The outer layer is always open to Unix sockets for Claude Code (`needs()` declares them, which turns `srt`'s seccomp filter off), so the inner layer's own filter is the only one left to refuse them. Without the setting it refused `socket(AF_UNIX)` with EPERM for every command whatever the Grants said, and tmux failed in a Workflow suite step. T-821 had dropped the setting along with the other Grant-driven ones. Everything else of the inner profile still names no Grant.

## Addendum: the step's cache is writable in Claude Code's inner profile (T-924)

Claude Code's inner profile sets `sandbox.filesystem.allowWrite` to the step's `cache` directory, the one `XDG_CACHE_HOME` names (T-922), and to nothing else. Without it, the inner layer let commands write only in the working directories, its own `<temporary>/claude-<uid>` and `<temporary>/cache/claude-cli-nodejs`, so `uv` could not create its cache and `uv run` failed with "Read-only file system". The path is fixed by the adapter and removed with the step's temporary directory; no Grant names it, and Grants still have no `write` key. Codex needed no change: its `:tmpdir` write already covers the cache.

## Addendum: a Grant may point variables into the step's cache (T-941)

`XDG_CACHE_HOME` helps only tools that follow XDG: `npm install` failed in a Claude Code step (`~/.npm` can't be made there) and `~/.cargo` is read-only. cdeck now sets `npm_config_cache` to `npm` in the step's cache wherever it sets `XDG_CACHE_HOME`, as npm is common and that variable moves only the cache. For any other tool a Grant may have `caches`, a mapping of variable name to a relative path inside the step's cache; the directories are made before the program starts. No path that can be written is added, and Grants still have no `write` key. Names that decide what code runs, or that cdeck, the Agent or the Sandbox rely on, are refused: the Agent could write what such a variable points at, and `srt` and the Agent's own process, outside the inner sandbox, would load it. An MCP server's Grants may not have `caches`, as it has `env` and a private home.

Turned down:

- **A Grant that sets arbitrary variables.** A cache is what is needed, and a file has no way to name a directory that differs for every step.
- **A list of tools built into cdeck** (`CARGO_HOME`, `GOMODCACHE` and so on). It is a list to maintain that never covers every Project's tools, and some of these variables also move configuration and installed programs, which the Project should choose.

## Addendum: no single file that others may replace is mounted writable (T-1022)

The Claude Code adapter declared `~/.claude.json` as a writable file, so `srt` bind-mounted that one file.
Claude Code, in a Session of the user's or anywhere else, saves it by renaming a new file over it, which leaves the mount on a deleted file.
Each command of a step starts Claude Code's own `bwrap`, which mounts `/dev/null` over the path, and Linux refuses to mount onto a deleted file: after one such save, every command of a running step failed, even `true`, with `Can't bind mount /oldroot/dev/null on /newroot/…/.claude.json: … No such file or directory`.
The error was seen in a step; that a rename is what causes it is inferred from the mounts.
A heavy test in `test_sandbox.py` sets out to reproduce it with no Agent; it can't run inside another Sandbox, where this change was made, so it has yet to be run.

So on Linux the adapter sets `CLAUDE_CONFIG_DIR` to `~/.claude`, where Claude Code then keeps `.claude.json`, and declares that directory as its only writable path.
A file replaced inside a mounted directory is found again by name.
A step's state is therefore `~/.claude/.claude.json`, shared by all steps and apart from the user's `~/.claude.json`, which a step no longer reads.
`~/.claude.json` stays among the login paths: no Grant may name it, and the inner profile hides it.

The rule holds for any Agent: what it must write is mounted as a directory, never as a single file that another program may replace.
Off Linux there is no `bwrap` and nothing changes, as `CLAUDE_CONFIG_DIR` may change where Claude Code finds its login on macOS (not checked).

## Addendum: no container backend (T-818)

Containers were turned down as a second Sandbox backend, so `srt` stays the only one.
The weaker outer layer comes from keeping the Agent's own sandbox on inside, to hide the login from the step's commands. A container would have to allow the same nesting, or let the commands read the login.
The way out of that is the proxy named under Considered Options, which keeps the login out of the Sandbox. It has to be proved first (T-1045).
The reasons in full, and when to look at containers again, are in [`.out-of-scope/container-sandbox-backend.md`](../../.out-of-scope/container-sandbox-backend.md).

## Addendum: no login proxy (T-1045)

The proxy named under Considered Options was turned down for now, without a prototype. The login stays inside the Sandbox, and the Agent's own sandbox stays on to hide it from the step's commands.
The providers' terms don't settle whether a subscription login may be used so. Steps with MCP servers, and macOS, would keep the weaker arrangement anyway.
`srt` has since gained masking of credentials, so cdeck would not need a proxy of its own.
The reasons in full, what was tried, and when to look at it again are in [`.out-of-scope/login-proxy.md`](../../.out-of-scope/login-proxy.md).

## Addendum: an Agent's process reaches the host that renews its login (T-1230)

An access token of Claude Code lasts about 8 hours. The domains its adapter declared held the API but not the host that renews the token, so a step that met an expired one failed with a 401, and so did every step after it until something outside the Sandbox renewed the login.
Codex had the same fault.
Each was reproduced with a made-up, expired login: without the host the renewal never left the Sandbox, and with it the server answered and refused the made-up token.
A real login being renewed inside a step was not seen.

So `needs` also declares `platform.claude.com` for Claude Code and `auth.openai.com` for Codex: the exact host, no wildcard.
Like the API it is for the Agent's process, and no Grant, Verify command or MCP server gets it from there.
The step's own commands can reach it, as they can the API, since the Agent's inner sandbox lets all network through to this one. They still can't read the login.

A step that fails because of the login anyway has a reason of its own, `login_failed`, which tells the user to log in again and Retry.

Turned down:

- **A link to log in, or a field for the code, in cdeck's page.** Anthropic's [terms](https://code.claude.com/docs/en/legal-and-compliance) don't settle whether a tool may pass a login along.
- **A long-lived token handed to each step.** cdeck would have to store a credential of the Agent, and so far it holds none.
