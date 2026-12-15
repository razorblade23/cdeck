import sqlite3
import threading
import time
from pathlib import Path

from cdeck.db import BUSY_TIMEOUT_SECONDS, make_engine


def _busy_timeout(url: str) -> int:
    engine = make_engine(url)
    with engine.connect() as connection:
        return connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one()


def test_a_database_file_waits_for_the_lock_for_the_busy_timeout(tmp_path: Path):
    assert BUSY_TIMEOUT_SECONDS == 15
    assert _busy_timeout(f"sqlite:///{tmp_path / 'x.db'}") == 15000


def test_a_timeout_in_the_url_wins(tmp_path: Path):
    assert _busy_timeout(f"sqlite:///{tmp_path / 'x.db'}?timeout=0.05") == 50


def test_an_in_memory_database_still_works_on_one_shared_connection():
    engine = make_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE t (id INTEGER)")
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO t VALUES (1)")
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM t").scalar_one() == 1


def test_a_write_waits_for_a_lock_that_is_released(tmp_path: Path):
    path = tmp_path / "x.db"
    engine = make_engine(f"sqlite:///{path}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE t (id INTEGER)")
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    errors: list[Exception] = []

    def write() -> None:
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("INSERT INTO t VALUES (1)")
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    thread = threading.Thread(target=write)
    thread.start()
    time.sleep(0.3)
    holder.execute("COMMIT")
    thread.join(5)
    holder.close()

    assert errors == []
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM t").scalar_one() == 1
