"""Part of the tmux Session host: the files in which Sessions save their exchanges
(ADR-0006), as `cdeck.agents.reporting` writes them. Each is named after its Session's key.
"""

import contextlib
import json
import logging
import os
import re
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime

from cdeck.agents.reporting import DRAFT_SUFFIX, EXCHANGE_SUFFIX, PROMPT_SUFFIX, SavedExchange
from cdeck.data_dir import data_directory
from cdeck.session_errors import SessionHostError

logger = logging.getLogger(__name__)

# The name of a file a Session saves: its key, then what the file is.
SAVED_NAME = re.compile(
    rf"([0-9a-f]{{32}})({re.escape(EXCHANGE_SUFFIX)}|{re.escape(PROMPT_SUFFIX)}"
    rf"|\.[0-9]+{re.escape(DRAFT_SUFFIX)})"
)


@dataclass(frozen=True)
class Exchange:
    """One prompt and the Agent's reply to it, from the last finished turn of the Agent itself, not
    of a subagent, in a Session that has ended.
    """

    task_id: int
    prompt: str  # empty if the Session reported none
    reply: str  # never blank
    finished_at: datetime  # UTC; when the turn finished
    # UTC. A Task created after this is not the Session's, though it has the same id.
    session_launched_at: datetime
    id: str  # the Session host's name for it


class ExchangeFiles:
    """The files in one directory, cdeck's own: by default one in the user's data directory.

    Its methods raise SessionHostError if the files can't be listed or removed.
    """

    def __init__(self, directory: str | os.PathLike[str] | None = None) -> None:
        self.directory = resolve_directory(directory)

    def ended(self, live_keys: Callable[[], Collection[str]]) -> list[Exchange]:
        """The exchange of every Session whose key is not among the live ones, which are asked for
        only if anything has been saved. What such a Session saved besides is removed.
        """
        # Listed before the live ones are asked for, so a Session found to have saved something
        # and not to be live has ended: one launched meanwhile is not among them.
        saved = self._saved_files()
        if not saved:
            return []
        ended = []
        for key in saved.keys() - set(live_keys()):
            for name in saved[key]:
                if name != key + EXCHANGE_SUFFIX:
                    # A prompt whose turn never finished, or a file never finished writing.
                    self._remove(name)
                elif exchange := self._read(key):
                    ended.append(exchange)
        return ended

    def discard(self, exchange: Exchange) -> None:
        """Remove the exchange. One already gone is not an error."""
        self._remove(exchange.id + EXCHANGE_SUFFIX)

    def _saved_files(self) -> dict[str, list[str]]:
        """The names of the files Sessions have saved, by the Session's key."""
        try:
            names = os.listdir(self.directory)
        except (FileNotFoundError, NotADirectoryError):  # nothing has been saved there
            return {}
        except OSError as error:
            raise SessionHostError(f"Could not read the saved exchanges: {error}") from error
        saved: dict[str, list[str]] = {}
        for name in names:
            if match := SAVED_NAME.fullmatch(name):
                saved.setdefault(match[1], []).append(name)
        return saved

    def _read(self, key: str) -> Exchange | None:
        """The exchange saved under the key; None if there is none to be had. A damaged one is
        removed.
        """
        name = key + EXCHANGE_SUFFIX
        try:
            with open(os.path.join(self.directory, name), "rb") as file:
                content = file.read()
        except FileNotFoundError:
            return None
        except OSError:
            logger.exception("Could not read the saved exchange %s", name)
            return None
        try:
            saved: SavedExchange = json.loads(content)
            return Exchange(
                task_id=saved["task_id"],
                prompt=_valid_text(saved["prompt"]),
                reply=_valid_text(saved["reply"]),
                finished_at=datetime.fromtimestamp(saved["finished_at"], UTC),
                session_launched_at=datetime.fromtimestamp(saved["launched_at"], UTC),
                id=key,
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            logger.warning("Removing the damaged saved exchange %s", name)
            self._remove(name)
            return None

    def _remove(self, name: str) -> None:
        """Remove a saved file, if it is still there."""
        try:
            remove_if_there(os.path.join(self.directory, name))
        except OSError as error:
            raise SessionHostError(f"Could not remove a saved exchange: {error}") from error


def remove_if_there(path: str) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)


def resolve_directory(directory: str | os.PathLike[str] | None = None) -> str:
    """The absolute path of the directory where exchanges are saved: the given one, or by default
    one in cdeck's data directory.
    """
    # Absolute, as what saves them runs in the Projects' directories.
    return os.path.abspath(directory or os.path.join(data_directory(), "exchanges"))


def _valid_text(text: str) -> str:
    """The text with whatever no encoding takes, a lone surrogate, replaced."""
    return text.encode("utf-8", "replace").decode("utf-8")
