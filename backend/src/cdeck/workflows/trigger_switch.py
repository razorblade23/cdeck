"""Switching a Workflow file's Trigger off in its text, so that all else stays as written."""

from typing import Any

import yaml

from cdeck.workflows import files


def switched_off(text: str) -> str | None:
    """The text with its Trigger `enabled: false`, changed in no other way.

    Text with no Trigger to switch off is given back as it is, as is text that can't be read as
    YAML, which can't run. None where the Trigger can't be switched off without rewriting more,
    as with one made by an alias.
    """
    try:
        document = files.load(text)
    except Exception:  # whatever the loader raises, as for `files.check`
        return text
    if not isinstance(document, dict):
        return text
    trigger = document.get("trigger")
    if not isinstance(trigger, dict) or trigger.get("enabled") is False:
        return text

    changed = _spliced(text)
    if changed is None:
        return None
    # Whatever the splice assumed, only a result that means exactly this is given.
    try:
        result = files.load(changed)
    except Exception:
        return None
    return changed if result == {**document, "trigger": {**trigger, "enabled": False}} else None


def _spliced(text: str) -> str | None:
    node = _value(files.compose(text), "trigger")
    if not isinstance(node, yaml.MappingNode):
        return None
    if (enabled := _value(node, "enabled")) is not None:
        return text[: enabled.start_mark.index] + "false" + text[enabled.end_mark.index :]

    # Where the last value ends, from which any space and newlines it took with it are left out.
    end = len(text[: node.value[-1][1].end_mark.index].rstrip()) if node.value else None
    if node.flow_style:
        at = node.end_mark.index - 1 if end is None else end
        entry = "enabled: false" if end is None else ", enabled: false"
        return text[:at] + entry + text[at:]
    if end is None:
        return None
    newline = "\r\n" if "\r\n" in text else "\n"
    line = " " * node.value[0][0].start_mark.column + "enabled: false"
    after = text.find("\n", end) + 1
    if not after:
        return text + newline + line
    return text[:after] + line + newline + text[after:]


def _value(node: Any, key: str) -> yaml.Node | None:
    """The node under this key of a mapping node; of a key given twice the last, as it is read."""
    if not isinstance(node, yaml.MappingNode):
        return None
    found = [value for name, value in node.value if name.value == key]
    return found[-1] if found else None
