"""The journal mode of a database in a file (ADR-0085): what a commit waits for, and the files that
then lie beside the database, which are protected and backed up with it.
"""

import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from cdeck import db
from cdeck.board import backups
from cdeck.db import make_engine
from cdeck.workflows.read_paths import ReadPathPolicy

# More than SQLite's own checkpoint waits for (1000 pages), in bytes.
WRITTEN = 2000 * 4096


def write_a_lot(engine: Engine) -> None:
    """Commit about `WRITTEN` bytes at once."""
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE filler (bytes BLOB)")
        connection.exec_driver_sql(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 2000) "
            "INSERT INTO filler SELECT zeroblob(4000) FROM n"
        )


def test_a_database_file_is_in_wal_mode_with_synchronous_normal(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'x.db'}")

    with engine.connect() as first, engine.connect() as second:
        for connection in (first, second):  # each connection has its own `synchronous`
            assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
            assert connection.exec_driver_sql("PRAGMA synchronous").scalar_one() == 1  # NORMAL


def test_a_commit_does_not_copy_the_wal_into_the_database(tmp_path: Path) -> None:
    database = tmp_path / "x.db"
    engine = make_engine(f"sqlite:///{database}")

    write_a_lot(engine)

    assert (tmp_path / "x.db-wal").stat().st_size > WRITTEN
    assert database.stat().st_size < WRITTEN  # the commit did not stop to do it


@pytest.fixture
def often(monkeypatch: pytest.MonkeyPatch) -> None:
    """Checkpoints without the wait between them. Asked for before `client`, which starts them."""
    monkeypatch.setattr(db, "CHECKPOINT_SECONDS", 0.01)


def test_the_app_copies_the_wal_into_the_database_while_it_runs(
    often: None, client: TestClient, database_file: Path
) -> None:
    write_a_lot(client.app.state.engine)

    give_up = time.monotonic() + 30
    while database_file.stat().st_size < WRITTEN and time.monotonic() < give_up:
        time.sleep(0.01)

    assert database_file.stat().st_size >= WRITTEN


def test_the_files_sqlite_keeps_beside_the_database_are_protected(tmp_path: Path) -> None:
    database = tmp_path / "x.db"
    engine = make_engine(f"sqlite:///{database}")
    policy = ReadPathPolicy(str(database), {}, runtime_paths=())

    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE t (id INTEGER)")
        connection.exec_driver_sql("INSERT INTO t VALUES (1)")
        beside = sorted(path.name for path in tmp_path.iterdir())
        assert {"x.db-wal", "x.db-shm"} <= set(beside)
        assert all(policy.problem(str(tmp_path / name)) is not None for name in beside)
        assert policy.problem(str(tmp_path / "other")) is None  # else the above says nothing


def test_a_backup_holds_what_is_still_in_the_wal_and_is_one_file(tmp_path: Path) -> None:
    database = tmp_path / "x.db"
    engine = make_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE t (id INTEGER)")
        connection.exec_driver_sql("INSERT INTO t VALUES (1)")
    assert (tmp_path / "x.db-wal").stat().st_size > 0  # not yet in the database file

    folder = tmp_path / "backups"
    backup = backups.back_up(str(database), folder, datetime(2027, 1, 1, tzinfo=UTC))

    assert list(folder.iterdir()) == [backup]
    with closing(sqlite3.connect(backup)) as copy:
        assert copy.execute("SELECT id FROM t").fetchall() == [(1,)]
        assert copy.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    assert list(folder.iterdir()) == [backup]
