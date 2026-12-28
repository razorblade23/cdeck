# Continue fresh clears the running conversation instead of restarting the Session

Status: accepted (T-1111), built, and tried with a real Claude Code 2.1.358 (T-1118, T-1120).

A Session whose Context use is high works better from a fresh conversation, but the old one holds what the Agent has learned. **Continue fresh** has the Agent write a handoff as its reply, saves that reply on the Task as a **Continuation Note**, sends `/clear` to the running Agent and then sends the Task's text with the full Note. You start it with a press; cdeck only offers it, more prominently once Context use reaches a threshold you set.

cdeck sends `/clear` rather than ending the Session, because of what becomes of work in the background. We ran Claude Code 2.1.358 with one background subagent and tried all three ways:

| | The subagent | Its result |
| --- | --- | --- |
| Ending the process, as Stop does | died at once | lost |
| `/clear` | ran to its end | arrived in the new conversation |
| `/compact` | ran to its end | arrived, and the Agent knew what it was |

A background shell of the main agent's outlives `/clear` in the same way (T-1118).

After `/clear` the new conversation knew nothing of the subagent and disowned its result. So the Continuation Note must list the background work still running, what it was asked and what to do with its result.

Consequences:

- cdeck types into a Session, which it otherwise does only to paste what you give it. It does so only after your press, and only once the main agent's turn is over with no prompt unanswered. An Enter of cdeck's can give a permission a subagent asks for just then, so tmux checks the reported state in one go with each key.
- `/clear` is sent only after a valid handoff is saved as a Note. A failed or interrupted turn, a reply that isn't a handoff, a prompt of your own meanwhile or a restart of cdeck leaves the conversation as it was. cdeck never picks up a half-done one by itself.
- The reply is saved by cdeck, from the exchange its hooks already record (ADR-0006), so no Project needs a permission rule for it, and nothing is cleared before the Note is known to exist.
- Work that reports back between the handoff and the clear is answered in the old conversation, so its result would be lost, while the Note still lists it as running. In the trial that happened whenever something ended while the handoff was written. So the hook keeps a log of the last turns, not only the last exchange, and cdeck waits for that turn to end and passes the report on after the Note (T-1120). The log is read again once the conversation is cleared, as there is always a moment in which one can still come. At first cdeck stopped instead and asked for another press, which cost a second handoff and could happen again.
- It depends on how each Agent's own prompt behaves, so it is offered only for an Agent it was tried with. That is Claude Code; Codex documents a `/clear`, but it is untried.

## Considered Options

- **Stop, then Start:** reuses what cdeck has and gives a clear success or failure, but kills background subagents and loses their work.
- **`/compact`:** keeps background work and the Agent's knowledge of it, but the summary is the Agent's own: it leaves nothing on the Task and can't be read or corrected there.
- **The Agent saves the Note with `cdeck task note`:** needs a permission rule in each Project, and an Agent's sandbox may block it.
- **A handoff skill of the user's:** not everyone has one, and the one we looked at saves to a temporary directory.
- **Doing it without asking at the threshold:** it ends a conversation and spends the plan's tokens, which is yours to decide.
