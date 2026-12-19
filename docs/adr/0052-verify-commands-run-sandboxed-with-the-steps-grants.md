# Verify commands run sandboxed with the step's Grants (amends ADR-0013)

Status: accepted. Amends ADR-0013.

ADR-0013 makes the Agent's own sandbox the boundary for every shell command of a step, and cdeck has no sandbox of its own. A step's Verify commands are run by cdeck, after its Agent has finished, and they run code the Agent may have changed: `pyproject.toml`, `package.json`, a `Makefile`, `.venv`, `node_modules`.

cdeck runs them under the same kind of sandbox as the step's Agent, with the step's own Grants: the Codex sandbox (`codex sandbox`) for a Codex step, and for a Claude Code step Claude Code's sandbox runtime or a bubblewrap profile cdeck builds, which a later change decides. Until then a Claude Code step with `verify:` fails. They never run unsandboxed. A sandbox that can't start fails the step as `verify_unavailable`.

Running them as you would be a deliberate way out of step containment: an Agent could write what it may not do into a test.
