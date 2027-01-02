"""Filling the `{{ ... }}` references of a Step's text (docs/workflows/spec.md).

A reference is plain: `task` (or `issue`, another name for it), `task.title`, one of the local
context names (`files.CONTEXT_REFERENCES`: `open_issues`, `files`, `commits`, `glossary`,
`kinds`, `areas`, `history`, `parallel_work`, `open_tasks`, `your_words`, `tasks_folder`,
`blocked_by`) or `<step>.<field>`, with no filters or logic. The
Task's text appears where `{{ task }}` or `{{ issue }}` is written.
"""

import re
from collections import Counter
from collections.abc import Callable, Collection, Mapping
from typing import Any, NamedTuple

from cdeck import note_author, note_category
from cdeck.workflows import findings
from cdeck.workflows.combining import entry_text, resolved_text
from cdeck.workflows.files import CONTEXT_REFERENCES, REFERENCE
from cdeck.workflows.records import CarriedMessage

HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


class RenderError(Exception):
    """A reference names a value there is none of. The message is meant for the user."""


def task_text(
    heading: str,
    title: str | None,
    body: str | None,
    notes: list[dict[str, Any]] | None,
    comments: list[dict[str, Any]] | None,
    assessment: str | None = None,
    categories: Collection[str] | None = None,
) -> str:
    """The approved Task as a Step is given it: its title, body, Notes and the visible Comments of
    its Issue, each with its author kept and every HTML comment, which GitHub doesn't show, left
    out. A Note is text an Agent may have written, so it is set out as a Comment is.

    A Superseded Note is never shown. `categories`, which may name `plain`, narrows the others to
    those Categories, but your own Notes and Carry-over Notes are always shown. The text ends with
    how many were left out, of each.
    """
    parts = [f"{heading}: {_visible(title)}"]
    if assessment:
        parts.append(assessment)
    if _visible(body):
        parts.append(_visible(body))
    left_out: Counter[str] = Counter()
    for note in notes or []:
        category = note.get("category")
        if note.get("superseded_by"):
            left_out[SUPERSEDED] += 1
        elif (
            categories is not None
            and note.get("author") != "user"
            and category != "carry-over"
            and (category or note_category.PLAIN) not in categories
        ):
            left_out[category or note_category.PLAIN] += 1
        else:
            parts.append(_note_text(note))
    for comment in comments or []:
        author = comment.get("author") or "a deleted account"
        parts.append(f"Comment by {author}:\n{_visible(comment.get('text'))}")
    if left_out:
        parts.append(_not_shown(left_out))
    return "\n\n".join(parts)


SUPERSEDED = "superseded"

# How one and several Notes of a Category are counted in the "Not shown" line.
_COUNTED = {
    "spec": ("spec", "specs"),
    "brief": ("brief", "briefs"),
    "decision": ("decision", "decisions"),
    "research": ("research", "research"),
    "report": ("report", "reports"),
    "triage": ("triage Note", "triage Notes"),
    "continuation": ("continuation", "continuations"),
    note_category.PLAIN: ("plain Note", "plain Notes"),
    SUPERSEDED: ("superseded", "superseded"),
}


def _note_text(note: Mapping[str, Any]) -> str:
    who = note_author.words(note.get("author"), you="the user")
    # A Run begun before Notes were held with their number has none to give.
    number = f" {note['id']}" if note.get("id") else ""
    category = f" ({note['category']})" if note.get("category") else ""
    # Whoever reads a triage Note must not take what it says for settled (ADR-0089).
    first_look = (
        ". Triage's first look, to be checked, not fact" if note.get("category") == "triage" else ""
    )
    return f"Note{number}{category} by {who}{first_look}:\n{_visible(note.get('text'))}"


def _not_shown(left_out: Counter[str]) -> str:
    counts = (
        f"{left_out[name]} {one if left_out[name] == 1 else several}"
        for name, (one, several) in _COUNTED.items()
        if left_out[name]
    )
    return f"Not shown: {', '.join(counts)}"


def _visible(text: str | None) -> str:
    return HTML_COMMENT.sub("", text or "").strip()


class Round(NamedTuple):
    """Questions an earlier Attempt of the step asked and the user's Answer, as the next one is told
    of them. `about` is, in a Combine step, the merge that Attempt was for, in words, and None in
    any other.
    """

    questions: str
    answer: str
    about: str | None = None


def said_text(your_words: str, heading: str = "##") -> str:
    """The section of a prompt cdeck writes that holds `{{ your_words }}` (ADR-0076)."""
    return f"{heading} What the user said during this Run\n\nGo by it.\n\n{your_words}\n"


def rounds_text(rounds: list[Round]) -> str:
    """What follows the rendered prompt of a step that has asked before: each round's questions
    and the user's Answer, oldest first, marked with what it was about where that is told.
    Nothing where there has been none.
    """
    if not rounds:
        return ""
    parts = [
        "You have asked the user about this before. Every round so far, oldest first, "
        "with their answers:"
    ]
    for number, (questions, answer, about) in enumerate(rounds, 1):
        name = f"Round {number}{f' (about {about})' if about else ''}"
        parts.append(f"{name}, you asked:\n{questions}\n\n{name}, they answered:\n{answer}")
    return "\n\n" + "\n\n".join(parts)


def steering_text(messages: list[CarriedMessage]) -> str:
    """What follows the rounds of a step that was Steered in an earlier Attempt: each Steering
    message, oldest first, marked delivered or not, and with what it was about where that is told.
    Nothing where there were none.
    """
    if not messages:
        return ""
    parts = [
        "The user gave you this guidance while you worked on this before. Every message so far, "
        "oldest first, each marked as delivered (you saw it) or not delivered (you did not):"
    ]
    for number, (text, delivered, about) in enumerate(messages, 1):
        mark = "delivered" if delivered else "not delivered"
        if about:
            mark += f", about {about}"
        parts.append(f"Steering message {number} ({mark}):\n{text}")
    return "\n\n" + "\n\n".join(parts)


def as_text(value: Any) -> str:
    """A value as it is written in a Step's text, a list one item to a line, and an item that is
    a Sub-issue's entry (it has an `issue_number` and a `title`) as `#<number> <title>`, followed
    by the files where it is of a Conflict that was resolved. It is also how a Condition's value is
    matched against its cases.
    """
    if isinstance(value, dict) and "issue_number" in value and "title" in value:
        return resolved_text(value) if "files" in value else entry_text(value)
    if isinstance(value, dict) and "merge_commit" in value and "tested" in value:
        others = value["other_files"]  # of a Merge step's Resolution (ADR-0068)
        changed = f"; also changed {', '.join(others)}" if others else ""
        return f"{', '.join(value['files'])}{changed}"
    if isinstance(value, findings.FindingsList):
        return findings.text(value)
    if isinstance(value, list):
        return "\n".join(as_text(item) for item in value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else str(value)


class Values(dict[str, Any]):
    """The values of a Step's references, where the local context names (`open_issues`, ...) are
    worked out by `context` when first rendered, so that only those a text names cost anything.
    """

    def __init__(
        self,
        values: Mapping[str, Any],
        context: Callable[[str], str] | None = None,
        context_names: tuple[str, ...] = CONTEXT_REFERENCES,
    ) -> None:
        super().__init__(values)
        self._context = context
        self._context_names = context_names

    def _lazy(self, name: object) -> bool:
        return self._context is not None and name in self._context_names

    def __contains__(self, name: object) -> bool:
        return super().__contains__(name) or self._lazy(name)

    def __getitem__(self, name: str) -> Any:
        if not super().__contains__(name) and self._lazy(name):
            assert self._context is not None
            self[name] = self._context(name)
        return super().__getitem__(name)


def render(text: str, values: Mapping[str, Any]) -> str:
    """The text with each reference replaced by its value, a list one item to a line.

    `values` maps `task`, `issue`, `task.title`, the context names and each `<step>.<field>` to what
    they stand for.
    """

    def fill(match: re.Match[str]) -> str:
        name = match.group(1).strip()
        if name not in values:
            raise RenderError(f"{{{{ {name} }}}} has no value.")
        return as_text(values[name])

    return REFERENCE.sub(fill, text)
