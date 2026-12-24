# Containers as a Sandbox backend

cdeck does not run Agent steps, Verify commands or MCP servers in containers. The Sandbox has one backend, built on `srt`.

## Why this is out of scope

Most of what containers were wanted for came with the Sandbox itself (T-817, ADR-0057): the whole Agent process is contained, one interface describes what every program of a Run may reach, and a Grant can name a container's fixed `IP:port`. A new Agent would still need an adapter to start it and read its output, whatever contains it.

What is left is that the outer layer of an Agent step is weaker than a full-strength `srt`, because the Agent's own sandbox runs inside it to keep the login from the step's commands. A container has the same choice to make:

- Keep the Agent's own sandbox inside, and the container must allow nested user namespaces too. There are still two layers that must agree.
- Switch it off, and the step's commands can read the Agent's login. That was ruled out in T-817.

What would remove the choice is keeping the login out of the Sandbox, which needs a proxy and not a container. That was turned down too, for now (T-1045): see [`login-proxy.md`](login-proxy.md).

Containers would also cost every user something:

- an image with the toolchains of each Project, to build and keep current;
- a container engine: a rootful Docker daemon is equivalent to root, rootless Podman behaves differently, and macOS runs a VM;
- a filtering proxy all the same, as containers don't filter by domain;
- the main repository's `.git` mounted anyway, as Worktrees share it.

Some limits of `srt` stay: a container can't be reached by name, a client that ignores the proxy can't connect, and a Claude Code step's command must narrow `NO_PROXY` itself.

None of this was tried with a container. It is reasoned from what the Sandbox does today.

## When to look at it again

- `srt` is abandoned, or breaks in a way that can't be worked around.
- A command is shown to get past a write deny of the Sandbox.
- The login proxy ([`login-proxy.md`](login-proxy.md)) is taken up again and works, so that a container could hold an Agent without its login.

A service container for each Run, such as a Kodi of its own, is a different request, turned down for reasons of its own (T-1044): see [`service-container-per-run.md`](service-container-per-run.md).

## Prior requests

- T-818: "Grill: run Agent steps and everything they start in containers"
