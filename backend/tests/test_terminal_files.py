"""Files of any type uploaded into a Terminal: how they are told apart and named, and how long
they are kept. Through the app, with a fake Session host.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import link, moved
from intake_helpers import sync_and_take_on
from task_ids import forget_the_task_sequence
from test_projects import make_project
from test_sync import REPO, make_synced_project
from test_sync_timer import wait_until
from test_tasks import board, make_task
from test_terminal import terminal
from test_terminal_images import (
    LIMIT,
    PNG,
    connection_name,
    joined,
    query,
    refused,
    upload,
)

from cdeck.config import Settings
from cdeck.main import create_app

PDF = b"%PDF-1.7\nthe rest of a PDF"


def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}",
        frontend_dist=tmp_path / "no-dist",
        session_watch_interval_seconds=0.01,
    )


@pytest.fixture
def app_client(
    tmp_path: Path, session_host: FakeSessionHost, github: FakeGitHub
) -> Iterator[TestClient]:
    """The app, sweeping files often."""
    app = create_app(settings(tmp_path), session_host=session_host, github=github)
    with TestClient(app) as client:
        yield client


def send(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    content: bytes = PDF,
    name: str = "report.pdf",
):
    connection = connection_name()
    with terminal(client, task_id, query(connection)) as socket:
        joined(socket, session_host)
        return upload(client, task_id, connection, content=content, name=name)


def keep_file(client: TestClient, session_host: FakeSessionHost, task_id: int) -> None:
    """Upload a file to the Task's Session, opening one if it has none."""
    if task_id not in {s.task_id for s in session_host.live_sessions()}:
        session_host.open(task_id)
    assert send(client, session_host, task_id).status_code == 204


def swept(session_host: FakeSessionHost) -> None:
    """Wait for a whole sweep from now."""
    before = session_host.sweeps
    wait_until(lambda: session_host.sweeps >= before + 2)


def kept(session_host: FakeSessionHost) -> int:
    swept(session_host)
    return len(session_host.files)


def task_of(client: TestClient, tmp_path: Path, **extra) -> int:
    return make_task(client, make_project(client, tmp_path)["id"], "a", **extra)["id"]


@pytest.mark.parametrize(
    "content",
    [
        PDF,
        b"2026-01-01 a log\n",
        b"a,b\n1,2\n",
        b"GIF89a...",
        b"\0\0\0\x18ftypheic",
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        b"RIFF\x20\0\0\0WAVEfmt ",
        b"\x89PNG",
        b"",
    ],
    ids=["pdf", "log", "csv", "gif", "heic", "svg", "wave", "cut-off-png", "empty"],
)
def test_any_other_content_is_kept_as_a_file_of_the_task(
    app_client: TestClient, session_host: FakeSessionHost, tmp_path: Path, content: bytes
) -> None:
    task_id = task_of(app_client, tmp_path)
    session_host.open(task_id)

    assert send(app_client, session_host, task_id, content=content).status_code == 204

    [file] = session_host.files
    assert (file.task_id, file.content) == (task_id, content)
    assert session_host.images == []
    assert session_host.pastes == [(task_id, file.path)]


def test_an_image_goes_the_image_way_whatever_its_name(
    app_client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task_id = task_of(app_client, tmp_path)
    session_host.open(task_id)

    assert send(app_client, session_host, task_id, PNG, "scan.pdf").status_code == 204

    assert [image.content for image in session_host.images] == [PNG]
    assert session_host.files == []


@pytest.mark.parametrize(
    ("uploaded", "saved"),
    [
        ("report.pdf", "report.pdf"),
        ("My Report (final).PDF", "My-Report--final-.PDF"),
        ("../../etc/passwd", "-..-etc-passwd"),
        (".env", "env"),
        ("..hidden.csv", "hidden.csv"),
        ("", "file"),
        ("..", "file"),
        ("a\0b\n.log", "a-b-.log"),
        ("x" * 300 + ".csv", "x" * 100 + ".csv"),
        ("a." + "y" * 300, "a." + "y" * 98),
        ("archive.tar.gz", "archive.tar.gz"),
    ],
)
def test_a_file_gets_a_safe_name_that_keeps_its_extension(
    app_client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    uploaded: str,
    saved: str,
) -> None:
    task_id = task_of(app_client, tmp_path)
    session_host.open(task_id)

    assert send(app_client, session_host, task_id, name=uploaded).status_code == 204

    assert Path(session_host.files[0].path).name == saved


@pytest.mark.parametrize("size", [LIMIT, LIMIT + 1], ids=["at-the-limit", "over-it"])
def test_a_file_can_be_at_most_30_mb(
    app_client: TestClient, session_host: FakeSessionHost, tmp_path: Path, size: int
) -> None:
    task_id = task_of(app_client, tmp_path)
    session_host.open(task_id)

    response = send(app_client, session_host, task_id, content=b"x" * size)

    if size == LIMIT:
        assert response.status_code == 204
        assert len(session_host.files[0].content) == size
    else:
        assert refused(response, session_host) == (422, "file_too_large")
        assert response.json()["message"] == "Files can be at most 30 MB."
        assert session_host.files == []


@pytest.mark.parametrize(("read_only", "reason"), [(True, "read_only"), (False, None)])
def test_a_read_only_or_not_live_terminal_saves_nothing(
    app_client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    read_only: bool,
    reason: str | None,
) -> None:
    task_id = task_of(app_client, tmp_path)
    session_host.open(task_id)
    connection = connection_name()

    if read_only:
        with terminal(app_client, task_id, query(connection, read_only=True)) as socket:
            joined(socket, session_host)
            response = upload(app_client, task_id, connection, content=PDF)
    else:
        response = upload(app_client, task_id, connection, content=PDF)

    assert refused(response, session_host) == (409, reason or "terminal_not_live")
    assert session_host.files == []


def test_files_survive_the_session_and_a_restart_while_the_task_is_not_in_done(
    tmp_path: Path, session_host: FakeSessionHost, github: FakeGitHub
) -> None:
    app = create_app(settings(tmp_path), session_host=session_host, github=github)
    with TestClient(app) as client:
        task_id = task_of(client, tmp_path)
        keep_file(client, session_host, task_id)
        session_host.end(task_id)
        assert kept(session_host) == 1

    app = create_app(settings(tmp_path), session_host=session_host, github=github)
    with TestClient(app):
        assert kept(session_host) == 1


def test_a_task_in_done_keeps_its_files_until_its_session_ends(
    app_client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task_id = task_of(app_client, tmp_path)
    keep_file(app_client, session_host, task_id)

    moved(app_client, task_id, "done")
    assert kept(session_host) == 1

    session_host.end(task_id)
    assert kept(session_host) == 0


def test_a_session_that_ended_while_cdeck_was_down_still_loses_a_done_tasks_files(
    tmp_path: Path, session_host: FakeSessionHost, github: FakeGitHub
) -> None:
    app = create_app(settings(tmp_path), session_host=session_host, github=github)
    with TestClient(app) as client:
        task_id = task_of(client, tmp_path)
        keep_file(client, session_host, task_id)
        moved(client, task_id, "done")
    session_host.end(task_id)

    with TestClient(create_app(settings(tmp_path), session_host=session_host, github=github)):
        assert kept(session_host) == 0


@pytest.mark.parametrize("live", [True, False], ids=["stopping-its-session", "without-one"])
@pytest.mark.parametrize("linked", [True, False], ids=["dismiss", "delete"])
def test_a_deleted_task_loses_its_files_and_one_with_its_id_never_has_them(
    app_client: TestClient,
    session_host: FakeSessionHost,
    github: FakeGitHub,
    tmp_path: Path,
    linked: bool,
    live: bool,
) -> None:
    project = make_synced_project(app_client, tmp_path)
    if linked:
        github.open_issue(REPO, 7)
        sync_and_take_on(app_client, project["id"])
        [task] = board(app_client, project["id"])["later"]
    else:
        task = make_task(app_client, project["id"], "a")
    keep_file(app_client, session_host, task["id"])
    if not live:
        session_host.end(task["id"])

    params = {"stop_session": "true"} if live else {}
    assert app_client.delete(f"/api/tasks/{task['id']}", params=params).status_code == 204
    # Before any sweep can have run, the next Task takes the id.
    forget_the_task_sequence(app_client)
    again = make_task(app_client, project["id"], "b")

    assert again["id"] == task["id"]
    assert kept(session_host) == 0


def test_a_refused_deletion_removes_no_files(
    app_client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task_id = task_of(app_client, tmp_path)
    keep_file(app_client, session_host, task_id)

    assert app_client.delete(f"/api/tasks/{task_id}").status_code == 409

    assert kept(session_host) == 1


def test_a_task_sync_finishes_as_not_planned_loses_its_files_as_any_in_done(
    app_client: TestClient, session_host: FakeSessionHost, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(app_client, tmp_path)
    github.open_issue(REPO, 7)
    sync_and_take_on(app_client, project["id"])
    [task] = board(app_client, project["id"])["later"]
    keep_file(app_client, session_host, task["id"])
    session_host.end(task["id"])

    github.close_issue(REPO, 7, reason="not_planned")
    sync_and_take_on(app_client, project["id"])

    assert app_client.get(f"/api/tasks/{task['id']}").json()["column"] == "done"
    assert kept(session_host) == 0


def test_a_task_a_link_removes_loses_its_files(
    app_client: TestClient, session_host: FakeSessionHost, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(app_client, tmp_path)
    github.open_issue(REPO, 7)
    sync_and_take_on(app_client, project["id"])
    [holder] = board(app_client, project["id"])["later"]
    task = make_task(app_client, project["id"], "mine")
    keep_file(app_client, session_host, holder["id"])
    session_host.end(holder["id"])

    assert link(app_client, task["id"], 7).status_code == 200

    assert kept(session_host) == 0


def test_a_cdeck_with_another_database_removes_none_of_the_files(
    tmp_path: Path, session_host: FakeSessionHost, github: FakeGitHub
) -> None:
    app = create_app(settings(tmp_path), session_host=session_host, github=github)
    with TestClient(app) as client:
        keep_file(client, session_host, task_of(client, tmp_path))
    other = settings(tmp_path).model_copy(
        update={"database_url": f"sqlite:///{tmp_path / 'other.db'}"}
    )

    with TestClient(create_app(other, session_host=session_host, github=github)):
        assert kept(session_host) == 1
