# Handoff notes come from the last exchange

A Handoff note is written from the last prompt and Claude's last reply, nothing more. Claude Code hooks save them to a file in cdeck's data directory, and once the Session ends cdeck condenses them with a small, separate `claude -p` call, falling back to an excerpt of the reply. Claude Code offers no hook that hands over a summary, so this is the cheapest source that stays out of your conversation and relies only on documented hook input. The price is that a note can be thin when the final reply says little about the work.

The file is a second thing hooks write, beside the Session state of ADR-0005. It is material for the Task, not state of a Session, and it must outlive the Session, even one that ends while cdeck is down or the server reboots. tmux stays the only source of truth about Sessions.

## Considered Options

- **Summarise the whole conversation** by resuming a copy of it: better notes, but each one processes the full history, with little help from the prompt cache.
- **Have the live Claude write the note**: no extra call, but it adds tool calls to your conversation and Claude may forget.
- **Read Claude Code's recap from the transcript**: free, but the transcript format is documented as internal and changeable, and a recap is not guaranteed to exist.
- **Keep the material in tmux** (as Session state is): it vanishes with the Session unless cdeck copies it first, so notes would be lost across downtime.

## Addendum: a note claims only what the exchange shows (T-1084)

A note could be wrong, not only thin: one said the Agent had not asked a question it had asked, and had answered, earlier in the Session. The material stays the last exchange. The model that condenses it is told that it sees only the end of a longer conversation, and to say nothing about what came before. In a trial with Haiku, two exchanges whose prompt asked for a question first were condensed eight times each way: seven of the notes written without this said or implied that no question had been asked, and none of those written with it.
