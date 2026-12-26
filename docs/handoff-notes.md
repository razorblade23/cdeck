# Handoff notes

A **Handoff note** is a short "where I left off" summary of a Task. cdeck writes it when a Session ends, however it ends, and you can edit, clear or write one in the Task panel or the [Focus view](focus-view.md#focus-view). Its [markdown is rendered](markdown.md), and a Card in Now or Next shows it as plain text, cut to two lines, while the Task has no live Session. A Task keeps only the latest. If it changes while you are editing it, the new note is shown beside your text before you save. There is nothing to set up.

## Where a note comes from

A note is made from one **exchange**: the last prompt and the Agent's reply to it, from the last finished turn of the main agent. For a [Codex Session](sessions.md#codex) the hook saves the reply Codex reports when a turn ends (`Stop`) and the prompt sent with it; a turn you interrupt ends with no `Stop`, so it leaves the exchange before it. Nothing else of the conversation is used, and a turn that failed or that you interrupted is passed over. cdeck's [hooks](sessions.md#session-state) save the exchange in a file in `$XDG_DATA_HOME/cdeck/exchanges`, or else `~/.local/share/cdeck/exchanges`, readable only by you, which is removed once cdeck has dealt with it.

Once the Session has ended:

1. The first 200 characters of the reply, on one line, appear at once as the note, marked **Excerpt**.
2. cdeck has the exchange condensed into two short lines, where the work stands and then the next step, which replace the excerpt a few seconds later.

If that model call fails, or takes longer than 60 seconds, the excerpt stays; the call is not retried, and cdeck's log says why it failed. An automatic note never replaces one from a later turn, and replaces your edit or clearing only if its turn finished after it. A Session with no finished turn leaves the note as it was, and so does one launched by an earlier version of cdeck that saves no exchange. An exchange that cdeck has not dealt with, because it was down or was shut down during the call, is picked up at the next start. Shutting cdeck down ends a call under way, and a call ended by SIGTERM, SIGINT or SIGHUP is likewise left for the next start.

## The model call, its cost and how to turn it off

Each ended Session with a finished turn costs at most one call, made by the Session's own Agent: on Claude's cheaper Haiku model for Claude Code, and on `gpt-6-luna` at low reasoning effort for Codex, unless you choose another. It is sent the first 8,000 characters of the prompt and the last 8,000 of the reply, however long the conversation was. None is made for a Task that has been deleted, or whose note is already newer.

cdeck runs `claude -p`, found on its `PATH`, apart from your Sessions, with `--safe-mode --no-session-persistence --tools ""`: it uses no tools, runs none of your hooks (those managed by an administrator still run), saves no session, adds nothing to the resume picker and changes none of your conversations. `CDECK_CLAUDE_ARGS` doesn't apply to it.

For a Codex Session cdeck runs `codex exec --ephemeral --ignore-user-config --ignore-rules --skip-git-repo-check --disable hooks -m <model> -c model_reasoning_effort="low" -o <file>`, found on its `PATH`, with the exchange on standard input: it loads none of your Codex configuration, rules or hooks and saves no session. `CDECK_CODEX_ARGS` doesn't apply to it. The call is cut short with SIGINT, which Codex answers by ending at once.

It uses your Claude Code or Codex login, and counts against its usage. **If `ANTHROPIC_API_KEY` is set in cdeck's environment, Claude Code uses that key instead**, and the calls are billed to it; with an invalid key every call fails, which leaves excerpts.

| Setting | Default | What it does |
| --- | --- | --- |
| `CDECK_HANDOFF_SUMMARY` | `true` | Whether the model call is made. With `false`, notes stay excerpts, which cost nothing. |
| `CDECK_HANDOFF_MODEL` | `haiku` | The model it uses for a Claude Code Session, as `claude --model` takes it. |
| `CDECK_CODEX_HANDOFF_MODEL` | `gpt-6-luna` | The model it uses for a Codex Session, as `codex -m` takes it. |

Both apply to all Projects.

## Known limits

- A note can be thin when the final reply says little about the work. The model is told that it sees only the end of a longer conversation, and to say nothing about what came before it. When the reply names no next step, the note says so.
- Claude Code also sends a prompt when a background subagent or shell finishes (`UserPromptSubmit` fires then too), so the saved prompt is not always one you typed.
- Whatever leaves a Session without a [Session state](sessions.md#session-state), such as `disableAllHooks`, a managed hook policy or `--bare`, also leaves it without a note.
