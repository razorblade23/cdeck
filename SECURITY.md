# Security

cdeck is for one person on their own machine. It has no login, and its terminal is effectively a shell on that machine, so anyone who can reach it can run anything as you. Bind it to `127.0.0.1` (the default) or reach it over [`tailscale serve`](docs/setup.md#over-tailscale-with-https), never `tailscale funnel` or any public address. [Setup](docs/setup.md#security) says more.

The Agents of a Workflow's Runs run in a Sandbox that reaches only what the Workflow file grants ([ADR-0057](docs/adr/0057-cdeck-owns-one-sandbox-for-the-programs-of-a-run.md)). A way out of it, or a way for another website open in your browser to reach cdeck ([Allowed hosts](docs/setup.md#allowed-hosts)), is a security problem.

## Reporting a problem

Please report it privately through GitHub's [private vulnerability reporting](https://github.com/razorblade23/cdeck/security/advisories/new), not in a public Issue. Say what it lets someone do, and how to reproduce it. You'll get an answer within a week.

Only the newest commit on `main` gets fixes.
