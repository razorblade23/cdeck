"""How Claude Code's hooks report the prompts of a Session, as far as cdeck has to tell one from
another. Seen with Claude Code 2.1.358, in what its `UserPromptSubmit` event gives.
"""

import re

# It puts a longer pasted text between these, with an id in each, and blank lines around them.
PASTED = re.compile(
    r'\s*<pasted_content id="[^"\n]*">\n(.*)\n</pasted_content id="[^"\n]*">\s*', re.S
)
# What it sends by itself when a subagent, a shell or a monitor in the background has something to
# tell is one or more of these, and nothing else.
NOTIFICATION_BEGIN, NOTIFICATION_END = "<task-notification>", "</task-notification>"


def is_same_prompt(typed: str, reported: str) -> bool:
    """Whether the prompt reported is the text cdeck typed, and nothing more."""
    pasted = PASTED.fullmatch(reported)
    return (pasted[1] if pasted else reported).strip() == typed.strip()


def is_background_report(reported: str) -> bool:
    """Whether Claude Code sent the prompt by itself, as background work had something to tell.
    One you send that is nothing but such a report can't be told from it.
    """
    text = reported.strip()
    return text.startswith(NOTIFICATION_BEGIN) and text.endswith(NOTIFICATION_END)
