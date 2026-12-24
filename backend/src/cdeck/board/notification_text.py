"""The words of every Notification about a Task: a title, and a body of one short line and the
Project's name. Pure, so that each kind reads alike (docs/notifications.md).
"""

import re

MAX_TITLE_TASK_CHARACTERS = 80  # of the Task's title in the title
MAX_LINE_CHARACTERS = 200  # of the body's first line

SESSION_LINES = {
    "needs_input": "Needs your input.",
    "ready": "Finished its turn and waits for your next prompt.",
}


def title(task_number: int, task_title: str) -> str:
    """`T-42 · Fix login redirect`, the Task's title cut to 80 characters."""
    return (
        f"T-{task_number} · {_cut(_one_line(task_title), MAX_TITLE_TASK_CHARACTERS, at_word=False)}"
    )


def body(line: str, project_name: str) -> str:
    """One short line, then the Project's name."""
    first = _cut(_one_line(line), MAX_LINE_CHARACTERS)
    return "\n".join(part for part in (first, project_name) if part)


def session_line(state: str) -> str:
    return SESSION_LINES[state]


def run_line(event: str, text: str) -> str:
    """The first line of a Run's Notification. `text` is what the event brought: a Notify step's
    message, a failure message, or the Run's own words for the other events.
    """
    if event == "failed":
        return f"The Run failed: {text}" if text.strip() else "The Run failed."
    if event == "time_limit":
        return f"{text}. Add time to keep it running."
    return text


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _cut(text: str, limit: int, at_word: bool = True) -> str:
    """The text, or if it is longer than the limit, the words that fit with `…` after them."""
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    # Back to a word boundary, unless the head is one long word.
    if at_word and text[limit - 1] != " " and " " in head:
        head = head[: head.rindex(" ")]
    return head.rstrip() + "…"
