"""The directories programs are run in."""

import os

from cdeck.session_errors import SessionHostError


def check_working_dir(working_dir: str) -> None:
    """Refuse a working directory the Agent could not be run in."""
    if not os.path.isdir(working_dir):
        raise SessionHostError(f"The working directory {working_dir} does not exist.")
    if not os.access(working_dir, os.X_OK):
        raise SessionHostError(f"The working directory {working_dir} cannot be entered.")
