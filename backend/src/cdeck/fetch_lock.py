"""A SQLite connection whose cursors fetch rows one thread at a time (ADR-0085).

`sqlite3` lets go of the interpreter lock and takes it back for every row. When several threads
each fetch hundreds of rows, they spend much of their time handing that lock around, and everything
else waits with them, a save among it. Fetching in turn avoids that.

The lock is held only while rows are fetched. A statement's execution can wait
`db.BUSY_TIMEOUT_SECONDS` for the write lock, so it must not be inside it.
"""

import sqlite3
import threading
from typing import Any

# One for the whole process, as the interpreter lock is.
_fetching = threading.Lock()


class _Cursor(sqlite3.Cursor):
    """`fetchone`, and so iteration, is left alone: it fetches one row a call. SQLAlchemy reads
    the rows of the app's queries with the two below.
    """

    def fetchall(self) -> list[Any]:
        with _fetching:
            return super().fetchall()

    def fetchmany(self, *args: Any, **kwargs: Any) -> list[Any]:
        with _fetching:
            return super().fetchmany(*args, **kwargs)


class Connection(sqlite3.Connection):
    """Pass as the `factory` of `sqlite3.connect`."""

    def cursor(self, factory: type[sqlite3.Cursor] = _Cursor) -> sqlite3.Cursor:
        return super().cursor(factory)
