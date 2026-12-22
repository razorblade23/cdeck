"""The two Kinds every Project has (ADR-0064), and how the list a Project stores reads. Facts only,
importing no model, as `board.models` reads them.
"""

from typing import Any

BUILT_IN = ("technical", "human")
# What each built-in Kind is for until you write your own description.
DEFAULT_DESCRIPTIONS = {
    "technical": "Work an Agent can do: a fix, a feature, a refactor.",
    "human": "Work for you, not an Agent.",
}


def with_built_ins(stored: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The Kinds a stored list stands for, each with `name`, `description` and `built_in`: the
    built-in ones first, whether stored or not, then the added ones as they stand. A built-in
    stored without a description has the shipped one.
    """
    written = {item["name"]: item.get("description") for item in stored}
    built_in = [
        {
            "name": name,
            "description": written.get(name) or DEFAULT_DESCRIPTIONS[name],
            "built_in": True,
        }
        for name in BUILT_IN
    ]
    added = [
        {"name": item["name"], "description": item.get("description") or "", "built_in": False}
        for item in stored
        if item["name"] not in BUILT_IN
    ]
    return built_in + added
