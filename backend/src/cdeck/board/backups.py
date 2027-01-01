"""Backing up the database once a day, keeping the newest 14 (ADR-0036). A backup is made with
SQLite's online backup, so one taken while cdeck writes is complete, under a temporary name that is
renamed once it is whole, so that a half-written one never counts as a backup. A failed backup is
remembered, with its reason, until one succeeds, and never stops cdeck.
"""

import logging
import os
import re
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

logger = logging.getLogger(__name__)

KEPT_BACKUPS = 14
BACKUP_EVERY = timedelta(days=1)
DEFAULT_FOLDER_NAME = "backups"
_STAMP = "%Y%m%dT%H%M%SZ"
# What a backup of cdeck's is called, and nothing else in the folder is.
_BACKUP = re.compile(r"cdeck-backup-(\d{8}T\d{6}Z)\.db")
_UNFINISHED = re.compile(r"cdeck-backup-\d{8}T\d{6}Z\.db\.partial")


@dataclass(frozen=True)
class BackupFailure:
    reason: str
    at: datetime


class BackupStatus:
    """Whether the last backup failed, readable from any thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failure: BackupFailure | None = None

    @property
    def failure(self) -> BackupFailure | None:
        with self._lock:
            return self._failure

    def set(self, failure: BackupFailure | None) -> bool:
        """Remember the failure, or None once a backup succeeded. True if that changed it."""
        with self._lock:
            changed = self._failure != failure
            self._failure = failure
            return changed


def default_folder(database_file: str) -> Path:
    """The folder beside the database that backups go to unless one is set."""
    return Path(database_file).parent / DEFAULT_FOLDER_NAME


def backups_in(folder: Path) -> list[tuple[datetime, Path]]:
    """cdeck's own backups in the folder, the oldest first. Nothing else is one."""
    found = []
    if folder.is_dir():
        for path in folder.iterdir():
            match = _BACKUP.fullmatch(path.name)
            if match and path.is_file():
                taken = datetime.strptime(match[1], _STAMP).replace(tzinfo=UTC)
                found.append((taken, path))
    return sorted(found)


def is_due(folder: Path, now: datetime) -> bool:
    """Whether the newest backup is more than a day old, or there is none."""
    found = backups_in(folder)
    return not found or now - found[-1][0] > BACKUP_EVERY


def back_up_to_keep(database_file: str, folder: Path, now: datetime, reason: str) -> Path:
    """A backup made before a change that can't be undone, named for the `reason`. It is not one
    of the daily backups, so pruning leaves it: it stays until you delete it.
    """
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return back_up(database_file, folder, now, name=f"cdeck-before-{reason}-{stamp}.db")


def back_up(database_file: str, folder: Path, now: datetime, name: str | None = None) -> Path:
    """Copy the database into the folder as a new backup, and return its path."""
    folder.mkdir(parents=True, exist_ok=True)
    name = name or f"cdeck-backup-{now.astimezone(UTC).strftime(_STAMP)}.db"
    final = folder / name
    partial = folder / f"{name}.partial"
    partial.unlink(missing_ok=True)
    source = sqlite3.connect(f"file:{database_file}?mode=ro", uri=True, timeout=15)
    try:
        target = sqlite3.connect(partial)
        try:
            source.backup(target)
            # The copy says it is in WAL mode, as its source. Without that it is one whole file,
            # with none of SQLite's side files, here and where you restore it to.
            target.execute("PRAGMA journal_mode=DELETE")
        finally:
            target.close()
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    finally:
        source.close()
    os.replace(partial, final)
    return final


def prune(folder: Path, keep: int = KEPT_BACKUPS) -> None:
    """Remove cdeck's own backups beyond the newest `keep`, and the unfinished ones a crash left."""
    own = backups_in(folder)
    for _, path in own[: max(len(own) - keep, 0)]:
        path.unlink(missing_ok=True)
    for path in folder.iterdir():
        if _UNFINISHED.fullmatch(path.name) and path.is_file():
            path.unlink(missing_ok=True)


def back_up_if_due(
    database_file: str,
    folder: Path,
    status: BackupStatus,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> bool:
    """Make a backup if the last is more than a day old, then prune. Whatever goes wrong is
    remembered in the status, with its reason, instead of raised. True if the status changed.
    """
    try:
        taken = now()
        if is_due(folder, taken):
            back_up(database_file, folder, taken)
            prune(folder)
        return status.set(None)
    except Exception as error:
        logger.exception("Could not back up the database")
        reason = str(error) or type(error).__name__
        return status.set(BackupFailure(reason, now()))


def run_backups(
    database_file: str,
    folder: Path,
    status: BackupStatus,
    changed: Callable[[], None],
    interval_seconds: float,
    stop: Event,
) -> None:
    """Back up now if due, and look again `interval_seconds` after each time, until `stop`."""
    while True:
        if back_up_if_due(database_file, folder, status):
            changed()
        if stop.wait(interval_seconds):
            break
