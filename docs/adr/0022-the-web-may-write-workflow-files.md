# The web may write Workflow files

cdeck's web API writes Workflow files, so that you can change one in the browser, from your phone too. The files stay user-level (ADR-0014): cdeck writes only to the Workflows directory in your configuration directory, only for names its loader accepts, and never into a Project's repository. A save carries a version of the content that was read and is refused if the file has changed on disk since, and one that is not a valid Workflow is refused unless you say to save it anyway. Writes are atomic, and a file that is a symlink is written through to its target. A save that widens a Grant or a Trigger of the file on disk is refused until the same request confirms it; the server decides, and where the file on disk is not valid everything counts as added. The web may also create, rename, duplicate and delete files there: none of these writes over a file, and renaming or deleting a symlink acts on the link, not its target.

## Considered Options

- **Read-only in the web**, editing on disk only: nothing new to attack, but a Workflow then can't be changed from a phone, and its error shows only after saving elsewhere.
- **Refusing Grants that reach cdeck's own API**, or adding a login or token: the risk below exists without the editor, and refusing names such as `localhost` would not cover every way to reach the API.

## Consequences

- An Agent step given certain Grants can reach cdeck's own API, which has no login. Through it the step could write Workflow files, Dispatch, answer Gates and open Terminals, which is a shell outside the sandbox. This exists today; the write endpoints add self-widening of Grants. cdeck will **not** refuse such Grants. The widening confirmation is no defence, as a request to the API can confirm itself.
  - With no domain Grant and no web tools: not reachable (documented, and observed by the containment prototype).
  - `domains` naming `localhost` or `127.0.0.1`: reachable by shell commands (from docs and source, not run).
  - `domains` naming the machine's tailnet IP with `tailscale serve` on: probably reachable (inferred).
  - `web_tools: true`: WebFetch may read, though not write, through the tailnet HTTPS name (inferred).
  - A bare `*` domain: untested.
- Files outside the Workflows directory can be written where a file in it is a symlink to them.
- There is no history or undo of a file.
