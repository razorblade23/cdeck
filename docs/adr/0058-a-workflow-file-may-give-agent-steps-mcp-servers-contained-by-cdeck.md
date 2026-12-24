# A Workflow file may give Agent steps MCP servers, contained by cdeck

Status: accepted. Partly built (T-816): T-826..T-830 are built (the `mcp_servers:` block and its widening, a Claude Code step starting each server wrapped and nested in its own Sandbox, `tools:` narrowing, and `mcp_unavailable`; T-830 had a Codex step refuse servers until T-831). T-833 makes a step wait two minutes for its servers to start. T-832, a real Run, passed. MCP servers in Codex steps are built (T-831), as the addendum below decided. Amends ADR-0013, which said a file can't add MCP servers.

VortexTeamMonorepo's Runs drive a headless Kodi through its own MCP server, `tools/kodi-mcp`. So a Workflow file may declare **MCP servers** in a named `mcp_servers:` block, beside `grants:`, and an Agent step names the ones it gets. The repository's `.mcp.json` and your own Claude Code or Codex configuration stay ignored. cdeck treats every server as untrusted code, whatever it is, and runs it in its Sandbox (ADR-0057). It is a general feature, not one tied to Kodi.

```yaml
mcp_servers:
  kodi:
    command: [sh, -c, 'UV_PROJECT_ENVIRONMENT="$TMPDIR/venv" exec uv run --quiet --frozen --project tools/kodi-mcp kodi-mcp']
    env: {KODI_URL: "http://172.30.0.21:8080", KODI_USERNAME: kodi, KODI_PASSWORD: kodi-test}
    grants: [kodi21, kodi21_log, pypi]
    tools: [status, rpc, log_read]   # optional; without it, all of the server's tools
```

- **`command`** is an argv list, run with no shell, in the step's directory. That directory is read-only to the server, even in a step that changes files.
- **`env`** holds literal values, documented as not secret, such as a throwaway container's login. No real credential reaches a Run.
- **`grants`** names Grants of the file, apart from the step's. Only `domains`, `read` and `unix_sockets` mean anything for a server; a server Grant with `web_tools` or `command_minutes` is refused.
- **`tools`** narrows the tools the step gets. Naming a server gives all of them.
- **Widening (ADR-0022).** You confirm a widening when a server is added, when any field of its block changes, or when a step names a server it didn't name before.

**Where it runs.** The Agent starts the server already wrapped by the Sandbox, inside the Agent's own Sandbox, as the T-820 prototype proved. A nested Sandbox sends its traffic through the outer one's proxy, so the Agent's process is allowed both the step's reach and its servers' reach.

**Failing.** A step whose server can't be contained, can't start, or isn't reported as connected when the Agent starts ends as `mcp_unavailable`, naming the server. It never runs without the server or with the server uncontained. Nothing is checked in advance at Dispatch.

**Claude Code first.** A Codex step that names a server fails as `mcp_unavailable`, saying Codex isn't supported yet: Codex's MCP configuration is untried, and `codex exec` cancels MCP calls on an approval prompt (openai/codex#24135).

**Reaching a container.** A server reaches a container at an `IP:port` that a `domains` Grant names, as ADR-0057 says. The container's address is fixed on a Docker network of your own. A Grant can't name a loopback port: that would also expose every other service you run on loopback.

**What a server needs to start is the file's business.** A file whose server installs its dependencies does so in the server's private temporary directory, with Grants for the package index. The server then runs the Worktree's own code.

## Considered Options

- **Workflows in the repository**, where the MCP server lives: turned down again, ADR-0014 stands. VortexTeamMonorepo gets Workflow files of its own at user level, copied from cdeck's, with no include.
- **Taking the repository's `.mcp.json`**: a branch could then add any server to a Run.
- **cdeck starts the server outside the Agent's Sandbox and relays its stdio**: the step's commands would then never reach what the server reaches. It would need a relay, and a Unix socket in Codex's outer layer. Turned down because no real credential reaches a Run, and Kodi's own `rpc` tool gives the Agent everything a command could get from Kodi.
- **Loopback Grants** (`127.0.0.1:port`, which srt's proxy can reach when a client uses it): turned down in favour of fixed bridge addresses, which need nothing new in cdeck.

## Consequences

- **A server's Grants don't keep its reach from the step.** While servers run nested, the Agent's process can reach what its servers reach. A Codex step's commands could reach it directly, and a Claude Code step's commands could if they set their own proxy. A server's Grants are declared apart only so that the step never names them.
- Two Runs on one shared container can disturb each other. A container for each Run was turned down (T-1044, `.out-of-scope/service-container-per-run.md`); a service that takes one Run at a time avoids it.
- Each Run of a server installed with `uv` downloads its dependencies again. A cache kept between Runs was turned down (T-834, `.out-of-scope/mcp-server-install-cache.md`); dependencies installed beforehand and read through a Grant avoid the download.

## Addendum: built for Claude Code (T-827)

- **The server's `srt` needs a `TMPDIR` of its own.** `srt` makes its bridge sockets in `TMPDIR`. A server started by the Agent inherits the Agent's, which the server's Sandbox can't see: its bridge then has no socket to connect to, and the server reaches no network at all (an empty reply, for a granted address and a public domain alike). The `--mcp-config` `env` therefore holds `TMPDIR`, the server's private temporary directory, for `srt` itself, and nothing else: `srt` is a node process outside the server's Sandbox with the Agent's reach, so a server's own `env` (`NODE_OPTIONS`, `LD_PRELOAD`) is set only after `srt`, inside its Sandbox. With it, a nested `srt` does send its traffic through the Agent's proxy: a real Claude Code, whole in the Sandbox, called a tool of a nested server that fetched a throwaway server on a granted `IP:port`.
- **Supervisor and adapter.** The supervisor wraps the commands (`cdeck.sandbox.wrap_server`) before the adapter's `build` and gives them to it, for an adapter that says `TAKES_MCP_SERVERS`; it also adds the servers' reach, and what the nested `srt` needs to be read, to the Agent's `needs` (`with_servers`). The adapter declares none of it.
- A Sandbox that can't wrap a server fails the step as `mcp_unavailable`, naming the server (T-829), as does a server Claude Code's `init` message doesn't report as `connected`.

## Addendum: Codex steps (T-831), decided

Tried for real with codex-cli 0.174.0, nested in cdeck's Sandbox (T-831 Notes 171 and 172). This replaces **Claude Code first**: a Codex step gets its servers like a Claude Code step does.

- **Configuration.** Each server is given to `codex exec` as one `-c mcp_servers.<name>=` override, an inline table, so that a tool name with a dot stays one key: `command`, `args` and `env` from the wrapped server. `--ignore-user-config` already keeps out the servers of your own Codex configuration, and the login keeps working.
- **Start-up.** Every server is `required = true`, so a server that doesn't start ends `codex exec` with exit 1 before the turn, and stderr names it (`required MCP servers failed to initialize: <name>: <reason>`). That ends the step as `mcp_unavailable`. A server that isn't required fails silently: `--json` reports no start-up status. `startup_timeout_sec` gives the two minutes that `MCP_TIMEOUT` gives Claude Code (T-833).
- **Approvals.** openai/codex#24135 is still open: with `approval_policy = "never"`, a tool call that needs approval is refused, and the server never sees it. Only the tools a step lists in `tools:` are approved, each with `tools.<tool>.approval_mode = "approve"`, and `enabled_tools` narrows the server to them. A step that names a server without `tools:` gets all its tools, none approved. Codex then calls only the tools a server marks read-only, or neither destructive nor open-world, and refuses the rest when they are called. Approval policy and the permission profile are unchanged.
- **Proxy.** Codex starts a server with a trimmed environment, so the server's `srt` doesn't see the proxy of the outer Sandbox, and a granted address answers 502. `env_vars` passes on the proxy variables (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`, in both cases). These are what the outer `srt` set, so this widens nothing.
- **Unix sockets.** The nested `srt` makes its bridge sockets, so a Codex step with servers declares `unix_sockets: true`. That turns `srt`'s seccomp filter off for Codex and its commands, as it always is for Claude Code (ADR-0057). A Codex step without servers keeps the filter.
