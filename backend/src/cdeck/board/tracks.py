"""What a Track's, a Kind's and an Area's name and description have in common (ADR-0061).

A Track is a rule in a Project's list (`board.routing`); the names of Kinds and Areas follow the
rules of a Track's name.
"""

import re
from collections.abc import Callable, Iterator
from typing import Any

from cdeck.board.errors import InvalidInput, RuleViolation

# A name: lowercase letters, digits and hyphens, starting with a letter.
NAME = re.compile(r"[a-z][a-z0-9-]*")
MAX_NAME = 24
MAX_DESCRIPTION = 300
# `triage` is a Project's pick of its own, and `untriaged` is what a Task without an Assessment
# shows.
RESERVED_NAMES = frozenset({"triage", "untriaged"})
MAX_NAMED = 3  # how many Tasks or Runs a refused removal names


def check_name(name: str, noun: str, code: str, shown: str = "") -> None:
    """Raise InvalidInput(`<code>_name_invalid`) unless the name, already lowercased, is one a
    Track's name could be and not a reserved one. `noun` is `Kind` or `Area`, `shown` what the
    message adds after the rule.
    """
    article = "An" if noun[0] in "AEIOU" else "A"
    if not NAME.fullmatch(name) or len(name) > MAX_NAME:
        raise InvalidInput(
            f"{code}_name_invalid",
            f"{article} {noun}'s name has lowercase letters, digits and hyphens, starts with a "
            f"letter and has at most {MAX_NAME} characters{shown}.",
        )
    if name in RESERVED_NAMES:
        raise InvalidInput(
            f"{code}_name_invalid", f"{name} can't be {article.lower()} {noun}'s name."
        )


def check_description(description: str, empty: str, too_long: str, code: str) -> str:
    """The description on one line (a prompt lists it as one), or InvalidInput(`<code>_description_
    empty`) or `<code>_description_too_long` with the given messages.
    """
    description = " ".join(description.split())
    if not description:
        raise InvalidInput(f"{code}_description_empty", empty)
    if len(description) > MAX_DESCRIPTION:
        raise InvalidInput(f"{code}_description_too_long", too_long)
    return description


def checked_entries(
    entries: list[dict[str, Any]], noun: str, code: str, field: str, empty: str, too_long: str
) -> list[dict[str, str]]:
    """A Project's list of Kinds or Areas as it is kept: names lowercased, descriptions on one
    line. Raises InvalidInput, at the entry's place in the request's `field`, for a name or
    description that can't be accepted, or a name used twice. `empty` and `too_long` are the
    messages about a description, in which `{name}` and `{most}` are filled in.
    """
    article = "an" if noun[0] in "AEIOU" else "a"
    kept: list[dict[str, str]] = []
    for place, entry in enumerate(entries):
        try:
            name = str(entry.get("name", "")).strip().lower()
            check_name(name, noun, code, f" ({name!r} does not)")
            if any(other["name"] == name for other in kept):
                raise InvalidInput(
                    f"{code}_name_taken", f"There is {article} {noun} called {name} already."
                )
            description = check_description(
                str(entry.get("description") or ""),
                empty.format(name=name),
                too_long.format(name=name, most=MAX_DESCRIPTION),
                code,
            )
        except InvalidInput as refusal:
            raise refusal.at(field, place) from None
        kept.append({"name": name, "description": description})
    return kept


def in_use_refusals(
    dropped: list[str], users_of: Callable[[str], list[str]], noun: str, code: str
) -> Iterator[RuleViolation]:
    """A RuleViolation(`<code>_in_use`) for each of the dropped Kinds or Areas that something
    uses, naming up to MAX_NAMED of its users. A save raises the first.
    """
    for name in dropped:
        if users := users_of(name):
            yield RuleViolation(
                f"{code}_in_use",
                in_use_message(
                    users,
                    "it",
                    f"Can't remove the {name} {noun}",
                    f"Change {{them}} to another {noun} first.",
                ),
            )


def in_use_message(users: list[str], noun: str, remove: str, fix: str) -> str:
    """The refusal to remove something named `noun`: up to MAX_NAMED users, then `and N more`.
    `remove` begins it (`Can't remove it`), `fix` says what to do with `them` (`it`).
    """
    shown = users[:MAX_NAMED]
    more = len(users) - len(shown)
    listed = (
        f"{', '.join(shown)} and {more} more"
        if more
        else (shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}")
    )
    one = len(users) == 1
    verb, them = ("uses", "it") if one else ("use", "them")
    return f"{remove}: {listed} {verb} {noun}. {fix.format(them=them)}"
