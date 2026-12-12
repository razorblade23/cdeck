"""Finding the `claude` to run."""

import os
import shutil

from cdeck.session_errors import SessionHostError


def find_claude(command: str) -> str:
    """The absolute path of `claude`, run as this command.

    Raises SessionHostError if there is none to run.
    """
    claude = shutil.which(command)
    if claude is None:
        raise SessionHostError(f"{command} is not installed or not on cdeck's PATH.")
    return os.path.abspath(claude)
