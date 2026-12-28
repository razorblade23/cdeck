"""How Claude Code's hooks report the prompts of a Session, as far as cdeck has to tell one from
another. Seen with Claude Code 2.1.358, in what its `UserPromptSubmit` event gives.
"""

import re
import unicodedata

# It puts a longer pasted text between these, with an id in each, and blank lines around them.
PASTED = re.compile(
    r'\s*<pasted_content id="[^"\n]*">\n(.*)\n</pasted_content id="[^"\n]*">\s*', re.S
)
# What it sends by itself when background work has something to tell is one or more of these, and
# nothing else: the report of a subagent that has ended, or word of a shell or a monitor.
SENT_BY_ITSELF = ("agent-message", "task-notification")
REPORT_BEGIN = re.compile(rf"<(?:{'|'.join(SENT_BY_ITSELF)})[ >]")
REPORT_ENDS = tuple(f"</{tag}>" for tag in SENT_BY_ITSELF)


def is_same_prompt(typed: str, reported: str) -> bool:
    """Whether the prompt reported is the text cdeck typed, and nothing more."""
    pasted = PASTED.fullmatch(reported)
    return _letters(pasted[1] if pasted else reported) == _letters(typed)


def _letters(text: str) -> str:
    """The letters and digits of the text, which are what it gives back as they were: it makes each
    tab four spaces, composes accents, leaves out invisible characters and puts a backslash into a
    `<pasted_content>` of the text's own.
    """
    return "".join(filter(str.isalnum, unicodedata.normalize("NFD", text)))


def is_background_report(reported: str) -> bool:
    """Whether Claude Code sent the prompt by itself, as background work had something to tell.
    One you send that is nothing but such a report can't be told from it.
    """
    text = reported.strip()
    return REPORT_BEGIN.match(text) is not None and text.endswith(REPORT_ENDS)
