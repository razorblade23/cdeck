# cdeck owns one Sandbox for the programs of a Run

Status: accepted, not built. Amends ADR-0013, ADR-0019 and ADR-0052.

A Run starts programs that cdeck treats as untrusted: the Agent of each Agent step, its Verify commands, and the MCP servers of T-816. Until now each was contained by a boundary cdeck doesn't own, with a translation of the Grants of its own: Claude Code's sandbox for its shell commands only, Codex's own sandbox around the whole Codex process, `srt` for a Claude Code step's Verify commands and `codex sandbox` for a Codex step's (ADR-0052). Neither Agent contains the stdio MCP servers it starts. Every new Agent would bring another sandbox adapter and another translation.

So cdeck has one **Sandbox**, behind one interface in a package of its own, `cdeck.sandbox`, beside `cdeck.agents`. It is given a program (argv, environment, directory) and what that program may reach, and gives back the program wrapped so that it runs contained. Like an adapter's builder, the code that wraps imports only the standard library, so that the supervisor can load it by path (ADR-0019). The supervisor wraps the argv the builder returns; the Verify code and the MCP code call the Sandbox themselves. One **Sandbox backend** provides it at first, built on `srt` (Anthropic's sandbox runtime, and with it `bwrap`); there is no setting to choose another. Containers (T-818) would be a second backend behind the same interface.

**Reach.** The Sandbox takes from Grants what is about reach: `domains`, `read` and `unix_sockets`, together with what cdeck adds itself: the directory and whether it may be written, the shared `.git`, the Task's files (ADR-0041), the protected configuration paths and the denied credential and runtime paths of ADR-0013. `web_tools` stays the Agent's, as a tool it offers, and `command_minutes` stays with whoever runs the command. The Workflow file doesn't change. Each MCP server has Grants of its own, apart from its step's, and nothing else.

**What an Agent needs is not a Grant.** An adapter no longer turns Grants into its Agent's profile. It declares what its Agent's process needs to run: its program, its login and state paths, its API domains. The Sandbox adds those to the Agent's process only. No Grant can name them, and Verify commands and MCP servers never get them.

**The login stays out of the commands' reach.** To wrap the whole Agent process, its login must be inside the Sandbox. The Agent's own sandbox therefore stays on inside cdeck's, for its shell commands, with one fixed profile per Agent that the adapter supplies: what the outer Sandbox allows, less the login. It translates no Grant. This needs the outer Sandbox to allow nested user namespaces, which `srt` says weakens its write denies.

**Failing.** Nothing runs uncontained, and nothing falls back. A Sandbox that can't start fails what it was to run: an Agent step as `sandbox_unavailable`, its Verify commands as `verify_unavailable`, a step whose MCP server can't be contained as `mcp_unavailable`. The message names what is missing. Nothing is checked in advance at Dispatch.

**Reaching a container.** Under `srt` a program's only way out is its proxy, and its `NO_PROXY` lists the private ranges, so a client that honours it gets no connection to a container's address at all. A `domains` Grant may name an `IP:port`; cdeck narrows `NO_PROXY` to loopback, and the container's address is fixed by your compose file. Reaching a container by name is left to T-818.

**Order.** Verify commands and MCP servers go through the Sandbox first: that is mostly a move, and T-816 waits on nothing else. While Agent steps are not yet wrapped, an MCP server's command, as written into the Agent's MCP configuration, is already wrapped by the Sandbox. A throwaway prototype then tries the whole Agent process, for both Agents, before Agent steps go through the Sandbox. Until they do, each Agent's own sandbox stays behind the seam, given by its adapter, as before.

Model steps (ADR-0028) run no program of the Run, and Sessions run with your own settings: neither goes through the Sandbox.

## Amendments

- **ADR-0013.** An Agent step's boundary is cdeck's Sandbox, around the whole Agent process, once Agent steps go through it. Claude Code's own sandbox remains, inside it, only to keep the login from the step's commands.
- **ADR-0019.** The sandbox and profile are no longer the adapter's. The adapter declares its Agent's needs and the fixed inner profile; the supervisor wraps the command.
- **ADR-0052.** Verify commands run in cdeck's Sandbox, with the step's Grants, whatever the step's Agent. `codex sandbox` is no longer used, and `srt` is needed for Codex steps' Verify commands too.

## Considered Options

- **A sandbox adapter for each Agent** (as before): no shared code, but a translation of Grants for every Agent, and none for MCP servers.
- **Only one description of reach, each Agent's own sandbox enforcing it**: less to build, but still a translation per Agent, the Claude Code process still uncontained, and MCP servers left to cdeck all the same.
- **Switching each Agent's own sandbox off inside cdeck's**: one layer, no nesting, but the step's commands could read the Agent's login and send it out over any domain granted.
- **A proxy of cdeck's that adds the login to the Agent's API calls**, so no login enters the Sandbox: the strongest, but much more to build, and it is unclear that a subscription login can be used so.
- **A bubblewrap profile of cdeck's own**: ADR-0052 already turned it down for the proxy and seccomp filter it needs.
- **Choosing a backend per Project now**: nothing to choose between until T-818.

## Consequences

- `srt`, before version 1, becomes needed for every Run with a Verify command or an MCP server, and later for every Agent step. Its version is pinned in `docs/setup.md` and nothing checks it at run time; a broken one shows as the failures above.
- Allowing nested user namespaces weakens `srt`'s write denies by an amount the prototype has to measure. If nesting doesn't work, or weakens too much, Agent steps stay behind their own sandbox until a container backend, and the rule that commands can't read the login stands.
- The step's commands can reach the Agent's API domains, without a token.
- `srt` cannot filter Unix sockets by path on Linux: a `unix_sockets` Grant opens them all, as ADR-0013 already says.
- A program ended by SIGINT or SIGTERM makes `srt` exit 0, so an exit code alone doesn't say how a wrapped program ended.
- How an MCP server starts once Agent steps are wrapped, inside the Agent's Sandbox or by cdeck outside it and bridged to it, is left to the prototype. The interface, a command to wrap with its Grants, is the same either way.
- What `srt` does was read from its source and documentation at version 0.0.84, not run: whole-process wrapping, nesting and reaching a Docker container are untried.
