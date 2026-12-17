"""Databases that start out migrated, for tests of anything but the migrations: copying one takes
a fraction of a millisecond, and replaying every migration over a hundred.
"""

from functools import cache

from sqlalchemy import Engine

from cdeck.db import make_engine, run_migrations


@cache
def _migrated() -> Engine:
    engine = make_engine("sqlite://")
    run_migrations(engine)
    return engine


def fill_migrated(engine: Engine) -> None:
    """Make an empty SQLite database one that has had every migration, so that the app's own run
    of them at startup finds nothing to do.
    """
    source, target = _migrated().raw_connection(), engine.raw_connection()
    try:
        source.driver_connection.backup(target.driver_connection)
    finally:
        source.close()
        target.close()
