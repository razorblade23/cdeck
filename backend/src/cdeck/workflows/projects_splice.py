"""Narrowing a Workflow file's `projects:` to one Project in its text, so that all else stays as
written.
"""

from typing import Any

import yaml

from cdeck.workflows import files
from cdeck.workflows.trigger_switch import value_node

_NOT_IN_PLACE = (
    "The copy's `projects:` can't be changed without rewriting the file. Write it in the file as "
    "a list of names, such as `projects: [name]`, first."
)


class NotNarrowed(Exception):
    """Why the `projects:` of a text can't be narrowed, in words for who asked."""

    def __init__(self, message: str = _NOT_IN_PLACE) -> None:
        super().__init__(message)


def narrowed(text: str, project: str) -> str:
    """The text with its top-level `projects:` holding only `project`, changed in no other way,
    but that the comments inside a block list go with the list.

    Raises `NotNarrowed` where that can't be done without rewriting more, as with a list made by
    an alias or holding an anchor of its own, text that can't be read as YAML, or no `projects:`.
    """
    document, problem = files.load(text)
    if problem is not None:
        raise NotNarrowed(f"{problem.rstrip('.')}. Fix the file first.")
    if not isinstance(document, dict) or "projects" not in document:
        raise NotNarrowed
    try:
        node = value_node(files.compose(text), "projects")
    except yaml.YAMLError as error:
        raise NotNarrowed from error
    if not isinstance(node, yaml.SequenceNode):
        raise NotNarrowed
    start = node.start_mark.index
    # An alias stands where its anchor was written, so both start with the anchor. The items
    # must be written here too, each on its own.
    if text[start] in "&!" or not all(_written_in(item, start) for item in node.value):
        raise NotNarrowed
    if node.flow_style:
        end = node.end_mark.index
        if _has_comment(text, node, end):
            raise NotNarrowed(
                "A comment inside the `[…]` list of `projects:` is in the way. Move it out of the "
                "list first."
            )
    else:
        # The list's own end mark lies past the comments and blank lines that follow it.
        end = node.value[-1].end_mark.index
    for written in _written(project, flow=bool(node.flow_style)):
        changed = text[:start] + written + text[end:]
        # Whatever the splice assumed, only a result that means exactly this is given.
        result, _ = files.load(changed)
        if result == {**document, "projects": [project]}:
            return changed
    raise NotNarrowed


def _written_in(item: Any, start: int) -> bool:
    """Whether the item is a plain or quoted scalar written after `start`, so not an alias."""
    return (
        isinstance(item, yaml.ScalarNode)
        and item.style in (None, "'", '"')
        and item.start_mark.index >= start
    )


def _has_comment(text: str, node: yaml.SequenceNode, end: int) -> bool:
    """Whether the flow list has a comment, which is a `#` outside its items."""
    at = node.start_mark.index
    for item in node.value:
        if "#" in text[at : item.start_mark.index]:
            return True
        at = item.end_mark.index
    return "#" in text[at:end]


def _written(project: str, *, flow: bool) -> list[str]:
    """Ways to write the list, the plainest first. Both are PyYAML's, which quotes whatever
    would not be read back as the same text.
    """
    return [
        yaml.safe_dump(
            [project],
            default_flow_style=flow,
            default_style=style,
            allow_unicode=True,
            width=float("inf"),
        ).rstrip("\n")
        for style in (None, '"')
    ]
