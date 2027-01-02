"""A Note's Category (ADR-0084): the one list of them, the same in every Project. A leaf module, so
the server and the `cdeck task` command, which share no other code, can both use it.
"""

from typing import Literal, get_args

Category = Literal[
    "spec", "brief", "decision", "research", "report", "triage", "continuation", "carry-over"
]
CATEGORIES: tuple[str, ...] = get_args(Category)
# The two only cdeck gives: its own features go by them.
CDECK_CATEGORIES: tuple[str, ...] = ("continuation", "carry-over")
# What a Note without a Category is called where one is named, as in a command or a filter.
PLAIN = "plain"
CategoryOrPlain = Category | Literal["plain"]
# Those a Task is expected to have one current Note of, so a second one is pointed out.
ONE_CURRENT: tuple[str, ...] = ("spec", "brief")
