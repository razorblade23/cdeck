import sqlite3
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cdeck.board import backups
from cdeck.config import Settings
from cdeck.main import create_app

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def make_database(path: Path, rows: int = 3) -> str:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE note (id INTEGER PRIMARY KEY, body TEXT)")
        db.executemany("INSERT INTO note (body) VALUES (?)", [(f"n{i}",) for i in range(rows)])
    return str(path)


def stamped(folder: Path, taken: datetime) -> Path:
    path = folder / f"cdeck-backup-{taken.strftime('%Y%m%dT%H%M%SZ')}.db"
    path.write_bytes(b"old")
    return path


def names(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir()}


def test_a_backup_is_made_when_there_is_none(tmp_path: Path) -> None:
    database = make_database(tmp_path / "cdeck.db")
    folder = tmp_path / "out"
    status = backups.BackupStatus()

    backups.back_up_if_due(database, folder, status, lambda: NOW)

    [(_, backup)] = backups.backups_in(folder)
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT count(*) FROM note").fetchone() == (3,)
    assert status.failure is None


def test_no_backup_is_made_while_the_last_is_a_day_old_or_less(tmp_path: Path) -> None:
    database = make_database(tmp_path / "cdeck.db")
    folder = tmp_path / "out"
    folder.mkdir()
    stamped(folder, NOW - timedelta(hours=23))

    backups.back_up_if_due(database, folder, backups.BackupStatus(), lambda: NOW)

    assert len(names(folder)) == 1


def test_a_backup_is_made_after_cdeck_was_off_for_weeks(tmp_path: Path) -> None:
    database = make_database(tmp_path / "cdeck.db")
    folder = tmp_path / "out"
    folder.mkdir()
    stamped(folder, NOW - timedelta(days=40))

    backups.back_up_if_due(database, folder, backups.BackupStatus(), lambda: NOW)

    assert len(names(folder)) == 2


def test_only_the_newest_14_of_its_own_backups_are_kept(tmp_path: Path) -> None:
    database = make_database(tmp_path / "cdeck.db")
    folder = tmp_path / "out"
    folder.mkdir()
    for days in range(2, 22):
        stamped(folder, NOW - timedelta(days=days))
    other = ["notes.txt", "cdeck-backup-2020.db", "cdeck-backup-20200101T000000Z.db.bak", "x.db"]
    for name in other:
        (folder / name).write_text("mine")

    backups.back_up_if_due(database, folder, backups.BackupStatus(), lambda: NOW)

    own = backups.backups_in(folder)
    assert len(own) == 14
    assert own[-1][0] == NOW
    assert own[0][0] == NOW - timedelta(days=14)
    assert set(other) <= names(folder)


def test_a_half_written_backup_is_never_one_and_is_cleaned_up(tmp_path: Path) -> None:
    database = make_database(tmp_path / "cdeck.db")
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / "cdeck-backup-20261215T000000Z.db.partial").write_text("half")

    assert backups.is_due(folder, NOW)
    backups.back_up_if_due(database, folder, backups.BackupStatus(), lambda: NOW)

    assert not [n for n in names(folder) if n.endswith(".partial")]
    assert len(backups.backups_in(folder)) == 1


def test_a_backup_taken_while_cdeck_writes_opens_and_is_complete(tmp_path: Path) -> None:
    database = make_database(tmp_path / "cdeck.db", rows=2000)
    folder = tmp_path / "out"
    stop = threading.Event()

    def write() -> None:
        db = sqlite3.connect(database, timeout=15, isolation_level=None)
        while not stop.is_set():
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO note (body) VALUES ('more')")
            db.execute("COMMIT")
        db.close()

    writer = threading.Thread(target=write)
    writer.start()
    try:
        time.sleep(0.1)
        backup = backups.back_up(database, folder, NOW)
    finally:
        stop.set()
        writer.join()

    with sqlite3.connect(backup) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT count(*) FROM note").fetchone()[0] >= 2000


def test_a_failed_backup_is_remembered_with_its_reason_until_one_succeeds(
    tmp_path: Path,
) -> None:
    database = make_database(tmp_path / "cdeck.db")
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a folder")
    status = backups.BackupStatus()

    changed = backups.back_up_if_due(database, blocked / "in", status, lambda: NOW)

    assert changed
    assert status.failure is not None
    assert status.failure.reason
    assert status.failure.at == NOW

    changed = backups.back_up_if_due(database, tmp_path / "ok", status, lambda: NOW)

    assert changed
    assert status.failure is None


@pytest.fixture
def backing_up(tmp_path: Path) -> Iterator[tuple[TestClient, Path]]:
    folder = tmp_path / "chosen"
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}",
        frontend_dist=tmp_path / "no-dist",
        backup_enabled=True,
        backup_dir=folder,
    )
    with TestClient(create_app(settings)) as client:
        yield client, folder


def test_cdeck_backs_up_at_startup_into_the_folder_set(
    backing_up: tuple[TestClient, Path],
) -> None:
    client, folder = backing_up
    deadline = time.monotonic() + 10
    while not backups.backups_in(folder) and time.monotonic() < deadline:
        time.sleep(0.05)

    [(_, backup)] = backups.backups_in(folder)
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT count(*) FROM project").fetchone() == (0,)
    assert client.get("/api/backups/status").json() == {"failure": None}


def test_the_default_folder_is_beside_the_database(tmp_path: Path) -> None:
    assert backups.default_folder(str(tmp_path / "cdeck.db")) == tmp_path / "backups"


def test_a_failed_backup_shows_in_the_status_and_cdeck_goes_on(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a folder")
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}",
        frontend_dist=tmp_path / "no-dist",
        backup_enabled=True,
        backup_dir=blocked / "in",
    )
    with TestClient(create_app(settings)) as client:
        deadline = time.monotonic() + 10
        failure = None
        while failure is None and time.monotonic() < deadline:
            failure = client.get("/api/backups/status").json()["failure"]
            time.sleep(0.05)

        assert failure["reason"]
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/projects").status_code == 200


def test_the_status_says_nothing_failed_by_default(client: TestClient) -> None:
    assert client.get("/api/backups/status").json() == {"failure": None}
