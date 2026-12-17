"""Part of the tmux Session host: the files uploaded into Sessions. The images pasted into a
Session are kept until it ends, and other files as long as their Task wants them. Those of one
owner, a Session or a Task, are in a directory of their own, named after it.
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
TASK_DIRECTORY = re.compile(r"[0-9a-f]{16}-[0-9]+-[0-9]+")  # named as `paste_file`'s `owner`


class SavedFiles:
    """The files under one directory, cdeck's own, in a directory for each owner. Only a directory
    whose name matches `owners` is ever removed. `kind` is what messages call the files.

    Its methods raise SessionHostError if a file can't be saved or removed.
    """

    def __init__(self, directory: str, owners: re.Pattern[str], kind: str) -> None:
        self._owners = owners
        self._kind = kind
        # Absolute, as a file's path is read in a Project's directory.
        self.directory = os.path.abspath(directory)
        # The owners whose files could not be removed when last tried, which has been logged.
        self._unremovable: set[str] = set()

    def save(self, owner: str, name: str, content: bytes) -> str:
        """Save a file of this owner's, readable only by the user, and return its path. `name` is
        a plain file name, which the file gets unless one of the owner's already has it: then a
        number goes before its extension.
        """
        directory = os.path.join(self.directory, owner)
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
                os.unlink(path)  # cut short
                raise
        except OSError as error:
            raise SessionHostError(f"Could not save the {self._kind}: {error}") from error
        return path

    def directory_of(self, owner: str) -> str | None:
        """The directory of this owner's files; None if it has none."""
        directory = os.path.join(self.directory, owner)
        return directory if os.path.isdir(directory) else None

    def discard(self, path: str) -> None:
        """Remove one file that `save` returned the path of, if it is still there."""
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError as error:
            raise SessionHostError(f"Could not remove the {self._kind}: {error}") from error

    def remove_unkept(self, kept: Callable[[], Collection[str]], scope: str = "") -> None:
        """Remove the files of every owner whose name begins with `scope` and is not among the
        kept ones, which are asked for only if there are any such files. An owner whose files
        can't be removed keeps none of the others from being tried; it is logged when it first
        fails, and raised every time.
        """
        # Listed before the kept ones are asked for, so an owner found to have files and not to
        # be kept is done with: one that began meanwhile is not among them.
        try:
            names = os.listdir(self.directory)
        except (FileNotFoundError, NotADirectoryError):  # nothing has been saved there
            return
        except OSError as error:
            raise SessionHostError(f"Could not read the saved {self._kind}s: {error}") from error
        saved = {name for name in names if name.startswith(scope) and self._owners.fullmatch(name)}
        if not saved:
            return
        failure: OSError | None = None
        for owner in saved - set(kept()):
            try:
                shutil.rmtree(os.path.join(self.directory, owner))
            except FileNotFoundError:
                pass
            except OSError as error:
                failure = error
                if owner not in self._unremovable:  # not at every try, a moment apart
                    self._unremovable.add(owner)
                    logger.warning("Could not remove the %ss in %s: %s", self._kind, owner, error)
                continue
            self._unremovable.discard(owner)
        if failure is not None:
            message = f"Could not remove saved {self._kind}s: {failure}"
            raise SessionHostError(message) from failure


def _create(directory: str, name: str) -> tuple[str, int]:
    """A new file in the directory, named as `SavedFiles.save` says, open for writing."""
    stem, extension = os.path.splitext(name)
    for number in itertools.count(1):
        numbered = name if number == 1 else f"{stem}-{number}{extension}"
        path = os.path.join(directory, numbered)
        try:
            return path, os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
    raise AssertionError("unreachable")
