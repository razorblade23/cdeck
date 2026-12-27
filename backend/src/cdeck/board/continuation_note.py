"""The Continuation Note (ADR-0072): what cdeck asks the Agent for, how it knows the answer, and
what it sends the fresh conversation.

The prompts are the same for every Project, so they name no tool, directory or skill of any one.
"""

HEADING = "# Continuation Note"  # what a handoff opens with, on a line of its own

HANDOFF_PROMPT = f"""\
This conversation is about to be cleared, and the work goes on in a fresh one that knows nothing \
of it. Write the handoff for it now, as your reply. cdeck saves your reply on the Task as a Note, \
so don't save it anywhere yourself.

The first line of your reply must be exactly this heading, with nothing before it:

{HEADING}

Below it, under headings of your own, say:

- The goal, and where the work stands.
- What was decided, and why.
- What was tried and didn't work.
- The next steps, in order.
- Changes that are not committed yet, and where they are.
- Skills worth using for what is left.
- Background work still running: every subagent and every background shell, with what it was \
asked and what to do with its result. Its result will arrive in the fresh conversation, which \
only knows of it from here. If there is none, say so.

Refer to specs, commits and files by name rather than repeating what they say. Leave out \
passwords, keys and other secrets. Start no new work, and use no tool you don't need for writing \
this. Don't ask me anything: if something is open, write it down as open."""


# What the prompt to the fresh conversation ends with, after the Note.
GO_ON = """\
Go on with the Task from the Continuation Note above. The conversation you wrote it in has been \
cleared. The background work it lists is still yours: its results will arrive here, so use them as \
the Note says instead of starting that work again."""


def fresh_prompt(starting: str, note: str) -> str:
    """What the cleared conversation is sent. `starting` is what a Start would send the Agent."""
    return f"{starting}\n\n{note}\n\n{GO_ON}"


def is_continuation_note(text: str) -> bool:
    """Whether the text opens with the heading, and says something below it."""
    heading, _, rest = text.strip().partition("\n")
    return heading.rstrip() == HEADING and bool(rest.strip())
