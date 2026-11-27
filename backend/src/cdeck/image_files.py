"""Part of the Session host adapter: the images pasted into Sessions, which are kept until their
Session ends. Those of one Session are in a directory of their own, named after the Session's key.
"""

import itertools
import logging
import os
import re
import shutil
from collections.abc import Callable, Collection

from cdeck.session_errors import SessionHostError

logger = logging.getLogger(__name__)

SESSION_DIRECTORY = re.compile(r"[0-9a-f]{32}")  # named after a Session's key


class ImageFiles:
    """The images under one directory, cdeck's own.

    Its methods raise SessionHostError if an image can't be saved or removed.
    """

    def __init__(self, directory: str) -> None:
        # Absolute, as an image's path is read in a Project's directory.
        self.directory = os.path.abspath(directory)
        # The keys whose images could not be removed when last tried, which has been logged.
        self._unremovable: set[str] = set()

    def save(self, key: str, name: str, content: bytes) -> str:
        """Save an image of the Session with this key, in a file only the user can read, and
        return its path. `name` is a plain file name, which the file gets unless one of the
        Session's already has it: then a number goes before its extension.
        """
        directory = os.path.join(self.directory, key)
        try:
            for made in (self.directory, directory):
                os.makedirs(made, mode=0o700, exist_ok=True)
                os.chmod(made, 0o700)  # whatever the umask, or if it was there already
            path, handle = _create(directory, name)
            try:
                with open(handle, "wb") as file:
                    os.fchmod(handle, 0o600)
                    file.write(content)
            except OSError:
                os.unlink(path)  # not an image, cut short
                raise
        except OSError as error:
            raise SessionHostError(f"Could not save the image: {error}") from error
        return path

    def remove_ended(self, live_keys: Callable[[], Collection[str]]) -> None:
        """Remove the images of every Session whose key is not among the live ones, which are
        asked for only if any images are kept. One whose images can't be removed keeps none of
        the others from being tried; it is logged when it first fails, and raised every time.
        """
        # Listed before the live ones are asked for, so a Session found to have images and not to
        # be live has ended: one launched meanwhile is not among them.
        try:
            names = os.listdir(self.directory)
        except (FileNotFoundError, NotADirectoryError):  # nothing has been saved there
            return
        except OSError as error:
            raise SessionHostError(f"Could not read the saved images: {error}") from error
        kept = {name for name in names if SESSION_DIRECTORY.fullmatch(name)}
        if not kept:
            return
        failure: OSError | None = None
        for key in kept - set(live_keys()):
            try:
                shutil.rmtree(os.path.join(self.directory, key))
            except FileNotFoundError:
                pass
            except OSError as error:
                failure = error
                if key not in self._unremovable:  # not at every try, a moment apart
                    self._unremovable.add(key)
                    logger.warning("Could not remove the images in %s: %s", key, error)
                continue
            self._unremovable.discard(key)
        if failure is not None:
            raise SessionHostError(f"Could not remove saved images: {failure}") from failure


def _create(directory: str, name: str) -> tuple[str, int]:
    """A new file in the directory, named as `save` says, open for writing."""
    stem, extension = os.path.splitext(name)
    for number in itertools.count(1):
        numbered = name if number == 1 else f"{stem}-{number}{extension}"
        path = os.path.join(directory, numbered)
        try:
            return path, os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
    raise AssertionError("unreachable")
