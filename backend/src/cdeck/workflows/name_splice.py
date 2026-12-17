"""Setting a Workflow file's shown name, its `name:`, in its text, so that all else stays as
written. The other name, the file name, is the id.
"""

import yaml

from cdeck.workflows import files
from cdeck.workflows.trigger_switch import value_node


def renamed(text: str, old: str | None, new: str) -> str:
    """The text with its top-level `name:` set to `new`, changed in no other way: where `old` is
    given, only if the name is exactly that.

    Given back as it is where there is no name to change, and where the name can't be changed
    without rewriting more, as with one made by an alias or text that can't be read as YAML.
    """
    document, problem = files.load(text)
    if problem is not None or not isinstance(document, dict):
        return text
    name = document.get("name")
    if name is None or name == new or (old is not None and name != old):
        return text

    try:
        node = value_node(files.compose(text), "name")
    except yaml.YAMLError:
        return text
    # A scalar written on its own, not one that also carries an anchor or a tag.
    if (
        not isinstance(node, yaml.ScalarNode)
        or node.style not in (None, "'", '"')
        or text[node.start_mark.index] in "&!"
    ):
        return text
    start, end = node.start_mark.index, node.end_mark.index
    for written in _written(new, node.style):
        changed = text[:start] + written + text[end:]
        # Whatever the splice assumed, only a result that means exactly this is given.
        result, _ = files.load(changed)
        if result == {**document, "name": new}:
            return changed
    return text


def _written(value: str, style: str | None) -> list[str]:
    """Ways to write the value, the one most like how the old name was written first. Where the
    plain one would be read as something else, such as a number, a quoted one is read back.
    """
    single, double = f"'{value}'", f'"{value}"'
    if style == "'":
        return [single, double]
    if style == '"':
        return [double, single]
    return [value, single, double]
