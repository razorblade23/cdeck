# Verify commands run sandboxed with the step's Grants (amends ADR-0013)

Status: accepted. Amends ADR-0013.

ADR-0013 makes the Agent's own sandbox the boundary for every shell command of a step, and cdeck has no sandbox of its own. A step's Verify commands are run by cdeck, after its Agent has finished, and they run code the Agent may have changed: `pyproject.toml`, `package.json`, a `Makefile`, `.venv`, `node_modules`.

cdeck runs them under the same kind of sandbox as the step's Agent, with the step's own Grants: the Codex sandbox (`codex sandbox`) for a Codex step, and Anthropic's sandbox runtime (`srt`) for a Claude Code step. They never run unsandboxed. A sandbox that can't start fails the step as `verify_unavailable`.

Running them as you would be a deliberate way out of step containment: an Agent could write what it may not do into a test.

## The sandbox of a Claude Code step (T-777)

Claude Code 2.1.353 has no command that runs another command in its sandbox on Linux (`claude sandbox run` is for Windows). Its sandbox is the sandbox runtime, published on its own as [`@anthropic-ai/sandbox-runtime`](https://github.com/anthropic-experimental/sandbox-runtime), with a command line, `srt`. cdeck writes `srt` a settings file for the Attempt and puts it before each Verify command. The research read version 0.0.84.

A bubblewrap profile of cdeck's own was the other choice. The filesystem rules would be short, but allowing only the granted domains needs a proxy and a bridge into the sandbox, and blocking unix sockets a seccomp filter: a second security boundary to write and keep right.

- `srt` lets commands read what is not denied, where Claude Code is told to block what is outside the working directories. So the settings deny the home directories too, and allow the Worktree, the shared `.git`, the temporary directory, the granted paths, the Task's files and `srt`'s own package. A toolchain under your home that the Agent reaches without a Grant may be hidden from the commands.
- `srt` is installed apart from cdeck, needs `rg` as well as `bwrap` and `socat`, and is before version 1. Without it the step fails as `verify_unavailable`.
- Where its seccomp helper can't run, `srt` warns and leaves unix sockets open. The places they are kept (`/run`, `/tmp`) stay denied.
