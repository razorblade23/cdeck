"""Only one thread at a time fetches the rows of a query (ADR-0085)."""

import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import OperationalError

from cdeck.db import make_engine

FETCHES = {
    "fetchall": lambda result: result.fetchall(),
    "fetchmany": lambda result: result.fetchmany(10),
}


def define(connection: Connection, function: Callable[[int], int]) -> None:
    """Have `f(i)` call `function`, which SQLite does while it steps to the row."""
    connection.connection.dbapi_connection.create_function("f", 1, function)


def select(connection: Connection):
    """Four rows of `f(i)`. The statement's execution computes the first, a fetch the others."""
    return connection.exec_driver_sql(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 4) "
        "SELECT f(i) FROM n"
    )


def in_threads(*works: Callable[[], None]) -> None:
    """Run each in its own thread, and fail rather than hang if one doesn't finish."""
    errors: list[BaseException] = []

    def run(work: Callable[[], None]) -> None:
        try:
            work()
        # Whatever a thread raises, a failed `assert` too, is asserted on by the caller, as it
        # would else end with the thread and let the test pass.
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=run, args=(work,), daemon=True) for work in works]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert errors == []
    assert not any(thread.is_alive() for thread in threads)


@pytest.mark.parametrize("fetch", FETCHES.values(), ids=FETCHES.keys())
@pytest.mark.parametrize("in_memory", [False, True], ids=["file", "memory"])
def test_the_fetches_of_two_threads_do_not_overlap(
    tmp_path: Path, in_memory: bool, fetch: Callable
) -> None:
    # Each database in memory has one connection, so two of them take two engines.
    url = "sqlite://" if in_memory else f"sqlite:///{tmp_path / 'x.db'}"
    first = make_engine(url)
    second = make_engine(url) if in_memory else first
    counting = threading.Lock()
    inside = most = 0

    def slow(i: int) -> int:
        nonlocal inside, most
        if i > 1:  # computed by the fetch
            with counting:
                inside += 1
                most = max(most, inside)
            time.sleep(0.02)
            with counting:
                inside -= 1
        return i

    both_executed = threading.Barrier(2, timeout=5)

    def read(engine: Engine) -> None:
        with engine.connect() as connection:
            define(connection, slow)
            result = select(connection)
            both_executed.wait()
            assert [row[0] for row in fetch(result)] == [1, 2, 3, 4]

    in_threads(lambda: read(first), lambda: read(second))

    assert most == 1


def test_a_write_waiting_for_the_write_lock_holds_up_no_read(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    engine = make_engine(f"sqlite:///{path}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE t (id INTEGER)")
    writing = threading.Event()
    errors: list[Exception] = []

    def write() -> None:
        try:
            with engine.begin() as connection:
                writing.set()
                connection.exec_driver_sql("INSERT INTO t VALUES (1) RETURNING id").fetchall()
        # Any error is kept for the assert below, as it would else end with the thread unseen.
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    def read() -> None:
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT id FROM t").fetchall() == []

    with closing(sqlite3.connect(path, isolation_level=None)) as holder:
        holder.execute("BEGIN IMMEDIATE")
        writer = threading.Thread(target=write)
        writer.start()
        assert writing.wait(5)
        time.sleep(0.3)  # the insert is now waiting for the write lock
        try:
            in_threads(read)
            assert writer.is_alive()
        finally:
            holder.execute("COMMIT")
        writer.join(5)

    assert errors == []


@pytest.mark.parametrize("fetch", FETCHES.values(), ids=FETCHES.keys())
def test_a_failed_fetch_leaves_reads_working(tmp_path: Path, fetch: Callable) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'x.db'}")

    def fails_at_the_third_row(i: int) -> int:
        if i == 3:
            raise ValueError("no third row")
        return i

    def read() -> None:
        with engine.connect() as connection:
            define(connection, lambda i: i)
            assert [row[0] for row in fetch(select(connection))] == [1, 2, 3, 4]

    with engine.connect() as connection:
        define(connection, fails_at_the_third_row)
        result = select(connection)
        with pytest.raises(OperationalError):
            fetch(result)

    in_threads(read)  # another thread: the one that failed holds nothing
