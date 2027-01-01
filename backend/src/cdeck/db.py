import logging
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from threading import Event
from urllib.parse import parse_qs, unquote, urlsplit

from alembic import command
from alembic.config import Config
from fastapi import Request
from sqlalchemy import Engine, event, make_url
from sqlalchemy.pool import QueuePool, StaticPool
from sqlmodel import Session, create_engine

from cdeck import fetch_lock, stopwatch

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# How long a write waits for the database's write lock before failing with "database is locked".
# Opening a Session under the lock runs git and tmux commands, up to about 14 s in all when each
# is as slow as its own timeout allows, so the wait must outlast that.
BUSY_TIMEOUT_SECONDS = 15

# How often the WAL of a database in WAL mode is copied into the database, and the WAL's length in
# pages past which a commit does it itself, if that has not kept up.
CHECKPOINT_SECONDS = 5
CHECKPOINT_BACKSTOP_PAGES = 16_384  # 64 MB

logger = logging.getLogger(__name__)


def make_engine(database_url: str) -> Engine:
    """Build the engine for a database URL.

    In-memory SQLite gets one shared connection: every new in-memory connection is a separate,
    empty database, so a pool of several would lose the schema.

    The values of a failed statement are left out of its error, and so of the log: some are
    secrets, such as push addresses.

    Every SQLite connection waits up to `BUSY_TIMEOUT_SECONDS` for the write lock, unless the URL
    sets its own `timeout`, and its cursors fetch rows one thread at a time (`fetch_lock`).

    A database in a file is kept in WAL mode with `synchronous=NORMAL` (ADR-0085), and its pool
    opens as many connections as are asked for, so that no request waits for one.
    """
    kwargs: dict = {"connect_args": {"check_same_thread": False}, "hide_parameters": True}
    url = make_url(database_url)
    sqlite = url.get_backend_name() == "sqlite"
    if sqlite:
        kwargs["connect_args"]["factory"] = fetch_lock.Connection
    if sqlite and "timeout" not in url.query:
        kwargs["connect_args"]["timeout"] = BUSY_TIMEOUT_SECONDS
    if database_url in ("sqlite://", "sqlite:///:memory:"):
        kwargs["poolclass"] = StaticPool
    # SQLAlchemy gives a database in a file a pool of connections, and one in memory none.
    in_file = sqlite and url.get_dialect().get_pool_class(url) is QueuePool
    if in_file:
        # A request holds its connection while it waits for the write lock, or for tmux or git
        # after a read. A limit would make others, a Take on among them, wait behind it.
        kwargs["max_overflow"] = -1
    engine = create_engine(database_url, **kwargs)
    if in_file:
        event.listen(engine, "connect", _commit_without_waiting_for_the_disk)
    return engine


def _commit_without_waiting_for_the_disk(connection: sqlite3.Connection, _record: object) -> None:
    """A commit holds the write lock, and in SQLite's default journal mode it waits for the disk
    several times: seconds each while other programs write a lot. In WAL mode with
    `synchronous=NORMAL` a commit doesn't, and readers and the writer don't block each other.
    A power cut can then undo the latest commits, but not damage the database.

    What does wait for the disk is copying the WAL into the database, which SQLite does inside
    the commit that finds it long enough. That is left to `run_checkpoints`.
    """
    (mode,), *_ = connection.execute("PRAGMA journal_mode=WAL").fetchall()
    if mode == "wal":  # in the other modes, NORMAL risks the database itself
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute(f"PRAGMA wal_autocheckpoint={CHECKPOINT_BACKSTOP_PAGES}")


def run_checkpoints(engine: Engine, stop: Event) -> None:
    """Copy the WAL into the database every `CHECKPOINT_SECONDS` until `stop`, so that no request
    waits for it (ADR-0085). A passive checkpoint holds up no reader and no writer.
    """
    if database_file(engine) is None:
        return  # in memory: one connection, which all threads share
    while not stop.wait(CHECKPOINT_SECONDS):
        try:
            with engine.connect() as connection:
                connection.exec_driver_sql("PRAGMA wal_checkpoint(PASSIVE)").fetchall()
        except Exception:
            logger.exception("Copying the WAL into the database")


def database_file(engine: Engine) -> str | None:
    """The SQLite file the engine opens, as an absolute path; None for a database in memory, or
    one that is not SQLite's.
    """
    if engine.url.get_backend_name() != "sqlite":
        return None
    # What SQLAlchemy hands to SQLite, which has a relative path resolved against the cwd.
    (name, *_), _ = engine.dialect.create_connect_args(engine.url)
    if name.startswith("file:"):  # a URI, with `uri=true`
        uri = urlsplit(name)
        if parse_qs(uri.query).get("mode") == ["memory"]:
            return None
        name = unquote(uri.path)
    if name in ("", ":memory:"):
        return None
    return os.path.abspath(name)


def run_migrations(engine: Engine) -> None:
    """Bring the database up to the latest migration. A no-op when already up to date."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def lock_out_other_changes(session: Session) -> None:
    """Take the database's write lock until the session commits, rolls back or closes.

    Whoever calls this before reading what it is about to change can rely on it: others that
    take the lock, or write, wait their turn. Call it before any read it protects, and never
    hold it while reading GitHub. A write that matches no row is enough to take the lock.
    """
    with stopwatch.spending(stopwatch.DATABASE):
        session.connection().exec_driver_sql("UPDATE project SET id = id WHERE 0")


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session
