# An install cache kept between Runs for MCP servers

cdeck does not keep a writable cache for an MCP server from one Run to the next. A server that installs its dependencies on start does so again in every Attempt.

## Why this is out of scope

A file can already avoid the download without anything from cdeck: install the dependencies once in a directory of your own, and give the server a `read` Grant for it. `docs/workflows/spec.md` shows how, under "Starting a server faster".

Tried with a real server of 16 tools, in its Sandbox nested in an Agent's, it answered `initialize` in 1.3 s, with no Grant for the package index. Outside the Sandbox, the same server took 10.4 s with nothing cached, 1.6 s with a kept uv cache and 0.7 s this way. So a cache would be more to build and no faster.

A kept cache would also cost what the Sandbox gives:

- **It would link Runs that are separate.** A server runs the Worktree's own code, which an Agent may have written. That code could change a package in the cache, and another Task's Run would then execute it.
- **It would not belong to the server alone.** Servers run nested in the Agent's Sandbox, so what a server may write, the Agent's process must be allowed to write too.
- **It would be the first writable place shared between Runs through a Workflow file.** Grants have no `write` key, on purpose (ADR-0057), and what a server needs to start is the file's business (ADR-0058).
- **It needs upkeep:** whose it is, how big it may get, and who clears it.

What the recipe leaves to you is installing again when the lock file changes. Until then Runs use the old dependencies.

uv's locking is not among the reasons: two servers started at once on one new cache both worked.

## Prior requests

- T-834: "Keep an MCP server's install cache between Runs, so it starts in seconds"
