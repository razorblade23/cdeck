"""What a Track's, a Kind's and an Area's name and description have in common (ADR-0061).

A Track is a rule in a Project's list (`board.routing`); the names of Kinds and Areas follow the
rules of a Track's name.
"""

import re

from cdeck.board.errors import InvalidInput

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
