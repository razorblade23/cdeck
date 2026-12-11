# You can steer a running Agent step

While an Agent step runs, you may Steer it: send a short Steering message, which the Agent reads once its current tool call finishes and acts on in the same conversation, without the step restarting. Before, a step heading the wrong way could only be watched, Cancelled and Retried, or fixed after it ended.

Only you Steer, in cdeck, on wide and phone layouts, as for a Gate (ADR-0016): never Issue text, another Run or a Workflow file. You can Steer the current Attempt of any Agent step that is Running, whatever its Run, Child Runs included, and whether or not it may change files. Not while it is Queued, Asking (an Answer covers that), cancelled but still stopping, or while its Run is At a Gate or At a Join. A Steering message is plain text of at most about 2,000 characters. It widens nothing: Grants, limits, the sandbox, the output schema and `fails_on` stay as approved, and the Run's Approval is untouched. It is not an Answer (ADR-0021): it starts no Attempt and settles nothing. It sends no Notification.

You have at most one Pending Steering message per Attempt. It cannot be edited or withdrawn, and the next can be sent once it is Delivered. It ends Delivered, when the Agent's stream shows it went into the conversation, or Not delivered, if the Attempt ended first. Either way, any later Attempt of the same Step, after an Answer or a Retry, is given every earlier Steering message of that Step after the rounds of questions and Answers, marked delivered or not. An undelivered message never starts anything by itself.

**Delivery.** The adapter now writes the prompt to stdin as Claude Code's stream-json input (`--input-format stream-json`, with `--replay-user-messages`), and the supervisor holds stdin open. cdeck writes each Steering message as a file in the Attempt's directory, as it does `cancel` (ADR-0019), so Steering works across a restart of cdeck. The supervisor sees the file and writes it to stdin as a user message under its own id, in a format the adapter builds from cdeck's own. Claude Code puts such a message into the conversation after the tool calls under way finish, and echoes it with that id at that moment, which is the Delivered signal: written to stdin is not delivered. The supervisor closes stdin at the first result with no Steering message behind it still waiting to be echoed, and a message it has not yet written by then is Not delivered. A message written just as a turn ends starts a new turn instead, whose output replaces the earlier one, as an Answer's does. A spike on Claude Code 2.1.341 confirmed this with `--json-schema`.

**The record.** The supervisor adds Steering entries, with their times and text, to the Attempt's `events.jsonl` as new event kinds: sent, delivered, not delivered. The live view and the Run drawer show them in line with the step's activity. The echo in `raw.jsonl` keeps the feed rebuildable from the raw stream. Nothing new is stored in the database.

This changes ADR-0011, which held that nobody can steer an Agent step; a permission prompt still can't be approved. It changes ADR-0019 in that cdeck writes a third kind of file to an Attempt's directory, the prompt goes to stdin as stream-json, and one Attempt may hold several turns of the Agent, each with its own result.

## Considered Options

- **A hook after each tool call adding context**: delivered at the right moment, but ADR-0019 turns hooks off in a step so that none can report to a Session, and keeps events out of hooks.
- **Claude Code's channels**: what a Session could use, but they don't register under `-p`, and deliver only between turns.
- **Interrupting the current tool call** (`priority: "now"`): faster, but ends the response as an error and leaves a half-done tool call to explain. Cancel stays the way to stop at once.
- **Several Pending messages, or withdrawing one**: Claude Code can cancel queued messages through an interrupt, but it adds states for little gain.
- **Delivered once written to stdin**: simpler, but would claim the Agent had read a message that died in its queue.
- **Counting turns in the supervisor across turns**: would keep `--max-turns` exact, but repeats a limit ADR-0019 leaves to Claude Code.

## Consequences

- `--max-turns` counts afresh in each turn, so a Steering message that starts a new turn gets a whole turn budget. The time and spend limits still cover the Attempt; with one Pending message at a time, each message adds at most one budget.
- A Steering message can make a step run longer, and cost more, than it would have.
- A supervisor of an earlier version (ADR-0015) never sees Steering files, so it says in `status.json` whether it takes them, and an Attempt whose supervisor doesn't shows no composer.
- `init` repeats on each turn, so only the first is read for an unknown skill.
- Cost per Attempt must account for several results in one Attempt.
- Whether the Agent did what it was told is not checked; the record shows only what you said, when, and that it was Delivered.
- When a second Agent arrives (ADR-0009), it must take messages mid-run, or say it can't, and the composer stays hidden.
