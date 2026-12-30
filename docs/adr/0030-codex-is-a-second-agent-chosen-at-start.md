# Codex is a second Agent, chosen at Start

Status: accepted. Amends ADR-0009, ADR-0013, ADR-0017 and ADR-0019. Amended by [ADR-0081](0081-a-step-can-fall-back-to-another-agent-when-a-plan-limit-is-reached.md): an Agent step may name a second Agent for a Plan limit.

cdeck drives Codex (OpenAI's Codex CLI) beside Claude Code, through the adapter seams of ADR-0009. Its interfaces had been shaped by Claude Code alone, so a second Agent changes them as ADR-0009 expected. What was learnt of Codex comes from its documentation, its source and a [throwaway prototype](https://github.com/razorblade23/cdeck/tree/prototype/codex-377/prototypes/codex-377) on Codex CLI 0.174 and Linux.

## Choosing an Agent

You pick the Agent at each Start, from those installed, with a global default that is first Claude Code. A conversation belongs for good to the Agent that began it, so Resume always reopens it with that Agent, whatever the default. An Agent that is no longer installed or logged in is not offered, and nothing of its Tasks or conversations is removed; resuming one of its conversations fails with a message saying why.

A Workflow file may name `agent:` for the whole file and on each Agent step. Absent, it means Claude Code, so no existing file changes meaning. It is not your default Agent, since a step's model, skill and limits are specific to its Agent, and changing the default would silently break them. A file whose step gives a field its Agent doesn't have, such as `usd` for Codex, is refused.

## Each seam is optional for an Agent

Every seam (launching, listing skills, condensing a Handoff note, running an Agent step) may be missing for an Agent. One that cannot be done to the standard of its ADR is left out and documented as not supported, never weakened. For Codex all four are built, the Agent step only while its containment holds (below).

## What changes in the interfaces

- **The conversation id may come after launch.** Codex makes its own id and has no way to be given one. A Session learns it from the hook's first report, into the `@cdeck_conversation` pane option, which already meant "once a prompt was sent". A step learns it from `thread.started` in the stream. A step that dies before then has no conversation to resume, and Retry begins a new one anyway.
- **A Session's display name and keys come from its Agent.** The front end names neither Agent and asks the back end how to type a newline: Escape then Enter for Claude Code, `C-j` for Codex.
- **A skill is shown the way its Agent invokes it**: `/name` for Claude Code, `$name` for Codex.
- **Plan limits belong to each Agent.** Each Agent's readings are kept and shown apart. ADR-0017's hold threshold stays one setting, checked against the Agent of the step it would hold.
- **A Handoff note is condensed by the Session's own Agent**, with a model setting for each Agent (`haiku` for Claude Code, `gpt-6-luna` at low effort for Codex).
- Codex's settings get names of their own, such as `CDECK_CODEX_ARGS`. Stored names saying "claude" stay as ADR-0009 kept them, and serve both Agents.

## Codex in a Session

cdeck's hooks reach Codex at each launch as `-c` overrides, with `--dangerously-bypass-hook-trust`, as Codex otherwise skips hooks you have not reviewed. Nothing is written to `~/.codex`. Any `-c` makes Codex run inside the pane rather than in its shared daemon, so the hooks find the pane as Claude Code's do. cdeck also marks the directory trusted for that launch and turns off the update check, so no dialog blocks the Session.

Session state comes from the hooks: a prompt makes it Working, `Stop` and `Interrupt` make it Ready, `PermissionRequest` makes it Needs input. Codex has no question tool and no failed-turn event, so a question asked in plain text shows as Ready, and a failed turn as Ready too. Context use and Plan limits come from the last `token_count` event in the conversation file the hooks name, and so change only at a hook, not continuously.

Skills are listed by asking `codex app-server` over stdio for `skills/list`, which sends no prompt.

## Codex in an Agent step

The supervisor of ADR-0019 runs `codex exec --json` with `--ignore-user-config`, `--ignore-rules`, hooks disabled, approval `never`, and a permission profile cdeck builds and passes as `-c` overrides, never `-s`, which would replace it. ADR-0013's boundary is kept, by different means:

- Codex has no tool list. Its only tools that reach files are shell commands and its patch tool, and both run under the profile, so the sandbox covers every read and write, not only commands. Web search is off unless `web_tools` is granted.
- The profile hides your home directory, Codex's own files, credentials and the runtime directory, gives the step its directory, the needed parts of its repository's `.git` and a private temporary directory to write, and has no network.
- `domains` are allowed through Codex's network proxy, an experimental feature. A step whose proxy can't start fails as sandbox unavailable.
- `unix_sockets` can't be granted to a Codex step: its sandbox blocks every socket, and a file granting them to one is refused.

**Limits.** Codex reports tokens and no cost, and has no budget or turn flags. A Codex step has a token limit, `limits.tokens`, in place of the spend limit, with a default when the file gives none, which the supervisor enforces by following the token counts the conversation file records. A turn limit is refused. The cost of a Codex step shows as not reported, never as $0.

**Outcome.** Codex treats an unknown `$name` as text, so cdeck checks the skill against the skill list before launch and fails the attempt as an unknown skill without spending anything. Every failure exits with 1, so the judge reads the conversation file: a `token_count` whose `rate_limit_reached_type` is set, or an error naming a Plan limit (Codex says "usage limit"), is Stopped by Plan limit, with the reset time from the same reading. As in ADR-0017, the first real hit confirms this. Codex writes no final usage when interrupted, so usage too comes from the conversation file, which a step therefore keeps, under `~/.codex/sessions`. That also lets you Resume a step's conversation in a Session. Condensing keeps nothing.

**Agent configuration in the repository.** A Codex Session trusts its directory and bypasses hook review, so hooks or settings that a step left in `.codex/` would run in your next Codex Session there, outside any sandbox. ADR-0013's rule for `.claude/` and `.mcp.json` is therefore widened, for the steps of every Agent: no step writes `.codex/` or `.agents/` at the top of its directory, which each Agent's sandbox enforces, and cdeck fails a step that changed one deeper down, though not inside a folder that was ignored by the rules in force when the step began, unless it is named for configuration or held tracked configuration then (ADR-0013). `AGENTS.md`, like `CLAUDE.md`, stays writable, and so can steer later steps and Sessions.

**Cancelling** sends SIGINT first, which Codex treats as an interrupt, as ADR-0019 does for Claude Code.

## Considered Options

- **One Agent for the whole of cdeck, or one per Project**: simpler, but no way to compare the two on the same work, which is why Codex is added now.
- **`agent:` absent meaning your default Agent**: shorter files, but a step's model and limits would change meaning when the default does.
- **Installing cdeck's hooks into `~/.codex/hooks.json`**, reviewed once: no trust bypass, but cdeck would write your Codex configuration, and you would review them again whenever their command changed. The bypass also runs any of your own enabled hooks you haven't reviewed; it is used only in Sessions, which you attend.
- **A private `CODEX_HOME` for each Session**: isolated, but your login, skills and conversations would have to be linked in, and conversations would land elsewhere.
- **Codex's experimental MCP status line** for usage: continuous figures, but behind a feature flag, and cdeck would have to supply an MCP server.
- **A price table to give Codex a spend limit**: rejected for the reason ADR-0019 gives.
- **Leaving Codex out of Agent steps**: safest, but the profile meets ADR-0013 in the prototype, so there was no reason to.

## Consequences

- Needs input is narrower for Codex than for Claude Code, and the docs say so.
- A Codex step's conversations sit in your Codex history among your own.
- Codex's network proxy is experimental, so a Codex upgrade may break granted domains; the step then fails, never runs open.
- The token limit, like the spend limit, can overshoot: the conversation file records counts only after each model call.
- Codex's private temporary space is whatever `TMPDIR` names, so the supervisor sets it to a directory of the step's own. Without it `/tmp` is read-only.
- A patch the sandbox refuses is not in the `--json` stream, only in the conversation file and the Agent's reply, so the parser reads permission denials from the conversation file.
- A command that reaches a domain not granted is ended as a whole, not only its request.
- `codex delete` refuses to run without a terminal unless given `--force` and an id.
- The interfaces now have two Agents behind them, and ADR-0009's list of Claude Code assumptions outside the adapter shrinks by the display name, the newline key, the skill prefix and the id known before launch.
