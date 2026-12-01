# The Agent sits behind an adapter

cdeck is to drive other Agents than Claude Code one day, so what is specific to Claude Code goes into an adapter while cdeck is still small enough to split cheaply. There is one generic tmux Session host, which is given the adapter, and each Agent does not implement the host itself, as that would repeat all the tmux work. Condensing a Handoff note and listing skills involve no live Session, so they are interfaces of their own. So is running a Workflow's Agent step, which ADR-0019 describes. An Agent reports on a Session through a shared record format in tmux and in cdeck's data directory, which keeps ADR-0005 and ADR-0006.

The interfaces are shaped only by what cdeck needs from Claude Code, with no second Agent studied, and there is no way to choose an Agent: it is wired in where cdeck starts. Every part is required, split by feature so that one can become optional later. Expect to change these interfaces when a second Agent arrives.

Names already stored keep saying "claude" (tmux options, settings such as `CDECK_CLAUDE_ARGS`), so that Sessions running across an upgrade and existing configuration keep working.

## Consequences

Some Claude Code assumptions stay outside the adapter, for whoever adds a second Agent:

- The frontend names Claude Code in its text and sends the keys Claude Code expects in a Terminal.
- Usage is a context percentage and the 5-hour and weekly plan limits.
- An image reaches the Agent as a pasted file path.
- A conversation has an id that is known before launch.
- A conversation id holds no space or line break, as the generic Session host splits tmux listings on spaces.
- The Handoff note model setting defaults to `haiku`.
- A skill's name is shown as what follows the `/` that invokes it.
- Some route docstrings, and so the API schema, name Claude Code.
