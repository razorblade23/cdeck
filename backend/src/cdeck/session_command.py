"""The `cdeck` command in a Session's PATH (ADR-0036).

cdeck keeps a small `bin` directory in its data directory, holding only a `cdeck` launcher that
runs this installation's Python on the command. That directory goes at the front of a Session's
PATH. The virtualenv never does, so nothing of it leaks into the Session, and the launcher works
from any directory, with any other virtualenv active.
"""

import os
import shlex
import sys
import tempfile

COMMAND_NAME = "cdeck"


def launcher_text(python: str) -> str:
    # `-I` keeps the working directory and the environment's PYTHON* variables out of the
    # imports, so a Project's own `cdeck` directory can't take the place of this one.
    return f'#!/bin/sh\nexec {shlex.quote(python)} -I -m cdeck.cli "$@"\n'


def ensure_command_directory(data_dir: str) -> str:
    """The directory holding the launcher, made and written if need be. Raises OSError."""
    directory = os.path.join(data_dir, "bin")
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, COMMAND_NAME)
    text = launcher_text(os.path.abspath(sys.executable))
    if _read(path) != text or not os.access(path, os.X_OK):
        # Replaced whole, so that a Session starting at the same time never finds half of it.
        handle, temporary = tempfile.mkstemp(dir=directory, prefix=".cdeck-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(text)
            os.chmod(temporary, 0o755)
            os.replace(temporary, path)
        except BaseException:
            os.unlink(temporary)
            raise
    return directory


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as file:
            return file.read()
    except OSError:
        return None
