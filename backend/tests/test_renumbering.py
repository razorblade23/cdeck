"""Renumber: a Project's Tasks take the numbers 1..n, and the old ones stay as aliases (T-1017).

`almanac` is made after `atlas` has three Tasks, and each of its Tasks is numbered with the id of
another of them. So its new numbers 1..3 are ids of `atlas`'s Tasks, which are to stay as they were.
Its directory holds only prose.
"""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from cdeck_cli_runner import CdeckCli
from fake_git import FakeGit
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import Session
from task_numbers import rotate_numbers
from test_projects import make_project
from test_start import started
from test_task_numbers import add_run
from test_tasks import make_task

from cdeck.board import backups
from cdeck.workflows import records
from cdeck.workflows.models import StoppingAgent

AGENT = {"X-Cdeck-Author": "agent"}


def folder(tmp_path: Path, name: str) -> Path:
    (tmp_path / name / "chapters").mkdir(parents=True)
    return tmp_path / name


def read(client: TestClient, path: str):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def of_project(client: TestClient, project: dict) -> list[dict]:
    return sorted(read(client, f"/api/projects/{project['id']}/tasks"), key=lambda t: t["id"])


def numbers(client: TestClient, project: dict) -> list[int]:
    return [t["number"] for t in of_project(client, project)]


@pytest.fixture
def atlas(client: TestClient, tmp_path: Path) -> dict:
    project = make_project(client, folder(tmp_path, "atlas"), "atlas")
    for title in ["Survey", "Legend", "Index"]:
        make_task(client, project["id"], title, body="See T-1 and T-5.")
    return project


@pytest.fixture
def almanac(client: TestClient, atlas: dict, tmp_path: Path) -> dict:
    """With Tasks of ids 4, 5 and 6, numbered 5, 6 and 4."""
    project = make_project(client, folder(tmp_path, "almanac"), "almanac")
    for title in ["Tides", "Moon", "Stars"]:
        make_task(client, project["id"], title)
    rotate_numbers(client, project["id"])
    return project


def renumber(client: TestClient, project: dict, **kwargs):
    return client.post(f"/api/projects/{project['id']}/renumber", **kwargs)


def renumbered(client: TestClient, project: dict) -> dict:
    response = renumber(client, project)
    assert response.status_code == 200, response.text
    return response.json()


def preview(client: TestClient, project: dict) -> dict:
    return read(client, f"/api/projects/{project['id']}/renumber")


def by_number(client: TestClient, project: dict, number: int) -> dict:
    return read(client, f"/api/projects/{project['id']}/tasks/by-number/{number}")


def everything(client: TestClient) -> list[str]:
    with client.app.state.engine.connect() as connection:
        return list(connection.connection.driver_connection.iterdump())


def backups_made(database_file: Path) -> list[Path]:
    return sorted((database_file.parent / "backups").glob("*"))


def test_tasks_are_numbered_in_the_order_they_were_made(
    client: TestClient, atlas: dict, almanac: dict
) -> None:
    before = of_project(client, atlas)
    ids = [t["id"] for t in of_project(client, almanac)]
    assert numbers(client, almanac) == [5, 6, 4]

    renumbered(client, almanac)

    assert numbers(client, almanac) == [1, 2, 3]
    assert [t["id"] for t in of_project(client, almanac)] == ids
    assert of_project(client, atlas) == before


def test_an_old_number_still_finds_its_task(client: TestClient, almanac: dict) -> None:
    tides, moon, stars = of_project(client, almanac)

    renumbered(client, almanac)

    for old, task, new in [(5, tides, 1), (6, moon, 2), (4, stars, 3)]:
        found = by_number(client, almanac, old)
        assert (found["id"], found["number"]) == (task["id"], new)


def test_cdeck_task_and_cdeck_run_resolve_an_old_number(
    client: TestClient, almanac: dict, tmp_path: Path
) -> None:
    tides = of_project(client, almanac)[0]
    add_run(client, tides["id"], state="completed")
    renumbered(client, almanac)
    cli = CdeckCli(client, tmp_path / "almanac")

    shown = cli("show", "T-5")
    runs = cli.run("list", "T-5")

    assert shown.code == 0, shown.err
    assert "T-1" in shown.out and "Tides" in shown.out
    assert runs.code == 0, runs.err
    assert "T-1" in runs.out


def test_a_new_task_skips_the_aliases(client: TestClient, atlas: dict, almanac: dict) -> None:
    renumbered(client, almanac)

    made = [make_task(client, almanac["id"], f"t{i}")["number"] for i in range(2)]

    assert made == [7, 8]
    assert make_task(client, atlas["id"])["number"] == 4


def test_a_deleted_tasks_aliases_stay_reserved(client: TestClient, almanac: dict) -> None:
    tides = of_project(client, almanac)[0]
    renumbered(client, almanac)

    assert client.delete(f"/api/tasks/{tides['id']}").status_code == 204

    assert client.get(f"/api/projects/{almanac['id']}/tasks/by-number/5").status_code == 404
    assert make_task(client, almanac["id"])["number"] == 7


def test_mentions_of_the_projects_tasks_are_rewritten_in_one_pass(
    client: TestClient, atlas: dict, almanac: dict
) -> None:
    tides, moon, _ = of_project(client, almanac)
    # 5 -> 1, 6 -> 2, 4 -> 3
    body = (
        "After T-5, T-6 and T-4. `T-5`\n```\nT-6\n```\n"
        "Not NOT-5, a/T-5, x.T-5, #T-5, T-5x, T-5-moon, T-5/moon, T-55 or T-1."
    )
    rewritten = (
        "After T-1, T-2 and T-3. `T-1`\n```\nT-2\n```\n"
        "Not NOT-5, a/T-5, x.T-5, #T-5, T-5x, T-5-moon, T-5/moon, T-55 or T-1."
    )
    patched = client.patch(f"/api/tasks/{tides['id']}", json={"title": "Before T-6", "body": body})
    assert patched.status_code == 200, patched.text
    client.put(f"/api/tasks/{moon['id']}/handoff-note", json={"text": "Builds on T-4."})
    noted = client.post(f"/api/tasks/{moon['id']}/notes", json={"text": "Waits for T-5"})
    assert noted.status_code == 201, noted.text
    add_run(client, tides["id"], state="completed")
    before = of_project(client, atlas)

    done = renumbered(client, almanac)

    found = read(client, f"/api/tasks/{tides['id']}")
    assert (found["title"], found["body"]) == ("Before T-2", rewritten)
    assert read(client, f"/api/tasks/{moon['id']}")["handoff_note"]["text"] == "Builds on T-3."
    assert [n["text"] for n in read(client, f"/api/tasks/{moon['id']}/notes")] == ["Waits for T-1"]
    assert of_project(client, atlas) == before
    with client.app.state.engine.connect() as connection:
        assert connection.execute(text("SELECT task_title FROM run")).scalar() == "Draw the map"
    assert done["mention_count"] == 8


def test_a_linked_tasks_title_and_text_stay(client: TestClient, almanac: dict) -> None:
    tides = of_project(client, almanac)[0]
    with client.app.state.engine.begin() as connection:
        connection.execute(
            text("UPDATE task SET issue_number = 9, title = 'T-6', body = 'T-4' WHERE id = :id"),
            {"id": tides["id"]},
        )
    client.post(f"/api/tasks/{tides['id']}/notes", json={"text": "T-6"})

    renumbered(client, almanac)

    found = read(client, f"/api/tasks/{tides['id']}")
    assert (found["title"], found["body"]) == ("T-6", "T-4")
    assert [n["text"] for n in read(client, f"/api/tasks/{tides['id']}/notes")] == ["T-2"]


def test_the_preview_says_what_would_change_and_changes_nothing(
    client: TestClient, almanac: dict, database_file: Path
) -> None:
    moon = of_project(client, almanac)[1]
    client.post(f"/api/tasks/{moon['id']}/notes", json={"text": "T-5 and T-4, not T-99"})
    before = everything(client)

    found = preview(client, almanac)

    assert everything(client) == before
    assert not backups_made(database_file)
    assert found["task_count"] == 3
    assert (found["old_first"], found["old_last"]) == (4, 6)
    assert (found["new_first"], found["new_last"]) == (1, 3)
    assert found["mention_count"] == 2
    assert found["texts"] == [
        {
            "task_id": moon["id"],
            "task_number": 6,
            "place": "note",
            "mentions": [{"old": 5, "new": 1}, {"old": 4, "new": 3}],
        }
    ]
    assert any("Pull requests" in kept for kept in found["keeps_old_numbers"])
    assert found["refusal_reason"] is None


def assert_refused(client: TestClient, project: dict, reason: str, database_file: Path) -> None:
    before = everything(client)

    response = renumber(client, project)

    assert response.status_code == 409, response.text
    assert response.json()["reason"] == reason
    assert response.json()["message"]
    assert everything(client) == before
    assert not backups_made(database_file)
    assert preview(client, project)["refusal_code"] == reason


def test_refused_where_a_new_number_is_an_old_one(
    client: TestClient, atlas: dict, database_file: Path
) -> None:
    rotate_numbers(client, atlas["id"])

    assert_refused(client, atlas, "renumber_overlap", database_file)


def test_refused_where_a_new_number_is_an_alias(
    client: TestClient, almanac: dict, database_file: Path
) -> None:
    renumbered(client, almanac)
    for path in backups_made(database_file):
        path.unlink()
    with client.app.state.engine.begin() as connection:
        connection.execute(
            text("UPDATE task SET number = number + 20 WHERE project_id = :p"), {"p": almanac["id"]}
        )
        connection.execute(
            text("UPDATE task_alias SET number = 2 WHERE project_id = :p AND number = 6"),
            {"p": almanac["id"]},
        )

    assert_refused(client, almanac, "renumber_overlap", database_file)


def test_refused_with_a_live_session(
    client: TestClient, git: FakeGit, almanac: dict, database_file: Path
) -> None:
    started(client, of_project(client, almanac)[0]["id"])

    assert_refused(client, almanac, "project_has_session", database_file)


def test_refused_with_an_unfinished_run(
    client: TestClient, almanac: dict, database_file: Path
) -> None:
    add_run(client, of_project(client, almanac)[0]["id"], state="at_gate")

    assert_refused(client, almanac, "project_has_run", database_file)


def test_refused_while_an_agent_is_stopping(
    client: TestClient, almanac: dict, database_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(records, "supervisor_alive", lambda pid, directory: True)
    with Session(client.app.state.engine) as db:
        db.add(StoppingAgent(project_id=almanac["id"], supervisor_pid=1, directory="/nowhere"))
        db.commit()

    assert_refused(client, almanac, "project_has_run", database_file)


def test_refused_for_an_archived_project(
    client: TestClient, almanac: dict, database_file: Path
) -> None:
    assert client.post(f"/api/projects/{almanac['id']}/archive").status_code == 200

    assert_refused(client, almanac, "project_archived", database_file)


def test_refused_for_an_agent(client: TestClient, almanac: dict) -> None:
    before = everything(client)

    response = renumber(client, almanac, headers=AGENT)

    assert response.status_code == 403, response.text
    assert everything(client) == before


def test_a_backup_of_how_it_was_is_kept(
    client: TestClient, almanac: dict, database_file: Path
) -> None:
    done = renumbered(client, almanac)

    backup = Path(done["backup_path"])
    assert backups_made(database_file) == [backup]
    with sqlite3.connect(backup) as copy:
        found = copy.execute(
            "SELECT number FROM task WHERE project_id = ? ORDER BY id", [almanac["id"]]
        ).fetchall()
    assert found == [(5,), (6,), (4,)]
    backups.prune(backup.parent, keep=0)
    assert backup.exists()


def test_nothing_changes_if_the_backup_fails(
    client: TestClient, almanac: dict, database_file: Path
) -> None:
    (database_file.parent / "backups").write_text("a file where the folder should be")
    before = everything(client)

    response = renumber(client, almanac)

    assert response.status_code == 502, response.text
    assert response.json()["reason"] == "backup_failed"
    assert everything(client) == before


@pytest.fixture
def failing_part_way(client: TestClient) -> Iterator[None]:
    """The database refuses the last kind of change Renumber makes."""
    with client.app.state.engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TRIGGER no_counter BEFORE UPDATE OF next_task_number ON project "
                "BEGIN SELECT RAISE(ABORT, 'broken'); END"
            )
        )
    yield


def test_a_failure_part_way_leaves_every_row_as_before(
    client: TestClient, almanac: dict, request: pytest.FixtureRequest
) -> None:
    moon = of_project(client, almanac)[1]
    client.post(f"/api/tasks/{moon['id']}/notes", json={"text": "T-5"})
    request.getfixturevalue("failing_part_way")
    before = everything(client)

    with pytest.raises(Exception, match="broken"):
        renumber(client, almanac)

    assert everything(client) == before


def test_renumbering_keeps_categories_and_superseded_marks(
    client: TestClient, almanac: dict
) -> None:
    tides, moon, _ = of_project(client, almanac)
    notes = f"/api/tasks/{moon['id']}/notes"
    old = client.post(notes, json={"text": "a", "category": "spec"}).json()
    client.patch(f"/api/notes/{old['id']}/mark", json={"superseded_by_task_id": tides["id"]})

    renumbered(client, almanac)

    [found] = read(client, notes)
    assert found["category"] == "spec"
    assert found["superseded"]["task_id"] == tides["id"]
    assert found["superseded"]["task_number"] == read(client, f"/api/tasks/{tides['id']}")["number"]
