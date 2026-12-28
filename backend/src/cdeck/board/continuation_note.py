"""The Continuation Note (ADR-0072): what cdeck asks the Agent for, how it knows the answer, and
what it sends the fresh conversation.

The prompts are the same for every Project, so they name no tool, directory or skill of any one.
"""

from collections.abc import Sequence
from typing import NamedTuple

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
this. Don't ask me anything: if something is open, write it down as open.

If background work reports back after the handoff, only acknowledge it, in a line. Don't act on \
it, whatever was to be done with it: cdeck passes the report on to the fresh conversation, which \
does that."""


# What the prompt to the fresh conversation ends with, after the Note.
GO_ON = """\
Go on with the Task from where the Continuation Note above leaves it, not from its beginning. The \
conversation you wrote it in has been cleared, but what it says was done or started still is. So \
don't start any of the background work it lists again, even where the Task says to start it. That \
work is still yours: its results will arrive here, unless they are above already. Use them as the \
Note says."""

# What comes before what is passed on.
CAME_IN_SINCE = """\
# Since the Continuation Note

The following came in after the Note above was written, so where the two differ, this is what \
holds. A result of background work that is here won't arrive again, so use it from here. One \
answer of yours can be to several of these at once. What you had answered is done as the answer \
says: don't do it again."""

REPORTED = "A report of background work"
ASKED = "A prompt of mine"
ANSWERED = "What you had answered by then:"
UNANSWERED = "You had not answered this prompt of mine yet, so do now what it asks."

# What is said if some may be missing there.
MAYBE_MORE = """\
cdeck couldn't read everything that came in after the Note above was written. Background work it \
lists as running may have ended, with its result lost: check on it before you wait for it."""


class PassedOn(NamedTuple):
    """What came in after the Note in the conversation that was cleared."""

    text: str  # as the Agent was given it
    answer: str | None  # what the Agent replied; None if nothing, or to a later one along with it
    is_own: bool = False  # whether it is a prompt of the user's, not a report of background work


def fresh_prompt(
    starting: str, note: str, since: Sequence[PassedOn] = (), all_known: bool = True
) -> str:
    """What the cleared conversation is sent. `starting` is what a Start would send the Agent, and
    `since` what came in after the Note, which may not be all unless `all_known`.
    """
    parts = [starting, note]
    if since:
        parts.append(CAME_IN_SINCE)
    for number, one in enumerate(since, 1):
        parts.append(f"## {number}. {ASKED if one.is_own else REPORTED}\n\n{one.text.strip()}")
        if one.answer is not None:
            parts.append(f"{ANSWERED}\n\n{one.answer.strip()}")
        elif one.is_own and all(later.answer is None for later in since[number:]):
            parts.append(UNANSWERED)
    if not all_known:
        parts.append(MAYBE_MORE)
    return "\n\n".join([*parts, GO_ON])


def is_continuation_note(text: str) -> bool:
    """Whether the text opens with the heading, and says something below it."""
    heading, _, rest = text.strip().partition("\n")
    return heading.rstrip() == HEADING and bool(rest.strip())
