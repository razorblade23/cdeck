import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from alembic import command
from alembic.config import Config
from fastapi import Request
from sqlalchemy import Engine, make_url
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from cdeck import stopwatch

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# How long a write waits for the database's write lock before failing with "database is locked".
# Opening a Session under the lock runs git and tmux commands, up to about 14 s in all when each
# is as slow as its own timeout allows, so the wait must outlast that.
BUSY_TIMEOUT_SECONDS = 15


def make_engine(database_url: str) -> Engine:
    """Build the engine for a database URL.

    In-memory SQLite gets one shared connection: every new in-memory connection is a separate,
    empty database, so a pool of several would lose the schema.

    The values of a failed statement are left out of its error, and so of the log: some are
    secrets, such as push addresses.

    Every SQLite connection waits up to `BUSY_TIMEOUT_SECONDS` for the write lock, unless the URL
    sets its own `timeout`.
    """
    kwargs: dict = {"connect_args": {"check_same_thread": False}, "hide_parameters": True}
    if make_url(database_url).get_backend_name() == "sqlite" and (
        "timeout" not in make_url(database_url).query
    ):
        kwargs["connect_args"]["timeout"] = BUSY_TIMEOUT_SECONDS
    if database_url in ("sqlite://", "sqlite:///:memory:"):
        kwargs["poolclass"] = StaticPool
    return create_engine(database_url, **kwargs)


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
