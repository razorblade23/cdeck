"""The journal mode of a database in a file (ADR-0085): what a commit waits for, and the files that
then lie beside the database, which are protected and backed up with it.
"""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from cdeck.board import backups
from cdeck.db import make_engine
from cdeck.workflows.read_paths import ReadPathPolicy


def test_a_commit_of_a_database_file_waits_for_no_disk(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'x.db'}")

    with engine.connect() as first, engine.connect() as second:
        for connection in (first, second):  # each connection has its own `synchronous`
            assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
            assert connection.exec_driver_sql("PRAGMA synchronous").scalar_one() == 1  # NORMAL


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
