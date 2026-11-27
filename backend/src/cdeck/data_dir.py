"""Where cdeck keeps its files, apart from its database."""

import os


def data_directory() -> str:
    """cdeck's own directory in the one the XDG Base Directory Specification names for an
    application's data, which outlives a reboot.
    """
    data = os.environ.get("XDG_DATA_HOME", "")
    if not os.path.isabs(data):  # unset, or a value the specification says to ignore
        data = os.path.expanduser("~/.local/share")
    return os.path.join(data, "cdeck")
