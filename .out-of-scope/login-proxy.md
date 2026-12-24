# A proxy that keeps the Agent's login out of the Sandbox

An Agent step's login stays inside cdeck's Sandbox, and the Agent's own sandbox stays on inside it to hide the login from the step's commands. cdeck does not run the Agent with a stand-in login that a proxy swaps for the real one.

## Why this is out of scope

The two layers work today. What a proxy would gain is a stronger outer layer, and an end to two layers that must agree (ADR-0057). That is not worth what it costs now.

**The providers' terms don't settle it.** Neither forbids it outright for your own login on your own machine, and neither allows it.

- Anthropic says of Claude.ai logins that "developers may not collect, store, or intermediate Claude.ai credentials or session tokens" ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance), read 2026-12-24). cdeck is open source and other people run it, so this could well apply.
- OpenAI documents a ChatGPT login behind an LLM proxy, but there Codex itself holds the login. For automation it recommends an API key.

**The gain is partial.**

- An MCP server runs in an `srt` nested in the Agent's (ADR-0058), so a step with servers would still need the weaker outer layer.
- `srt` masks files on Linux only. On macOS today's arrangement would have to stay beside the new one.

**More than the login needs protecting.** The Agent's own sandbox also hides the rest of `~/.claude` or `~/.codex` from commands: your conversations, and settings your own Sessions load, which the Agent's process can write. With it off, each step would need a private directory for these.

**Tokens expire.** A refresh made inside would bring real tokens into the Sandbox, so something outside must do it. For Codex, a second refresher could log out your own Sessions.

**Commands could still spend your plan** through the proxy, though they couldn't take the login.

## What is known, for next time

cdeck would not have to write a proxy. `srt` 0.0.84 has one: `credentials.files` with `mode: "mask"` puts a stand-in in the login file, and `network.tlsTerminate` (experimental) lets its proxy put the real value back on the way to the hosts named. It ends with the step, not with cdeck.

This was tried with a made-up token and a local plain-HTTP server, without nested user namespaces and without all Unix sockets. The program saw only the stand-in, the server got the real token, and the login file could not be written or replaced. It was not tried over TLS, nor with a real Agent or login.

## When to look at it again

- People who use cdeck report problems with the two layers, or ask for this.
- A newer `srt` handles it better, for example with masking that is no longer experimental, works on macOS, or takes care of refreshing.
- A provider says plainly that a subscription login may be used this way.

## Prior requests

- T-1045: "A proxy that adds the Agent's login, so that no login enters the Sandbox"
