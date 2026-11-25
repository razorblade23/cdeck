"""Overlapping Syncs, and changes made while a Sync is under way.

Requests here overlap, so the app runs on a database file: an in-memory database has one
connection, which concurrent requests would share.
"""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Thread

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_sync import REPO, make_synced_project, sync
from test_tasks import board, titles

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def client(tmp_path: Path, github: FakeGitHub) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    with TestClient(create_app(settings, github=github)) as client:
        yield client


def test_overlapping_syncs_of_a_project_run_one_after_the_other(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "old title")
    second_status: list[dict] = []
    second = Thread(target=lambda: second_status.append(sync(client, project["id"])))

    def overlap() -> None:
        github.edit_issue(REPO, 1, title="new title")
        second.start()
        second.join(timeout=0.5)  # time to overtake the first Sync, if nothing holds it back

    github.during_fetch = overlap

    first_status = sync(client, project["id"])
    second.join(timeout=10)

    assert first_status["last_error"] is None
    assert second_status[0]["last_error"] is None
    # The older read never overwrites the newer one.
    assert titles(board(client, project["id"])["later"]) == ["new title"]


class LabelsWatched(tuple):
    """An Issue's labels that run `on_read` the first time Sync reads them, which is while it is
    applying the snapshot to the board.
    """

    on_read: Callable[[], object] | None

    def __iter__(self):
        hook, self.on_read = self.on_read, None
        if hook is not None:
            hook()
        return super().__iter__()


@pytest.mark.parametrize(
    "change",
    [
        lambda client, project, task: client.post(f"/api/projects/{project}/archive"),
        lambda client, project, task: client.patch(
            f"/api/projects/{project}", json={"github_repo": "octo/elsewhere"}
        ),
        lambda client, project, task: client.delete(f"/api/tasks/{task}"),
    ],
    ids=["archive", "repo change", "deletion"],
)
def test_a_change_made_while_a_snapshot_is_applied_waits_for_the_sync_to_finish(
    client: TestClient, github: FakeGitHub, tmp_path: Path, change: Callable
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]
    responses = []
    request = Thread(target=lambda: responses.append(change(client, project["id"], task["id"])))
    overtook: list[bool] = []

    def make_the_change() -> None:
        request.start()
        request.join(timeout=0.5)
        overtook.append(not request.is_alive())

    labels = LabelsWatched(("bug",))
    labels.on_read = make_the_change
    github.edit_issue(REPO, 1, labels=labels)

    status = sync(client, project["id"])
    request.join(timeout=10)

    assert overtook == [False]
    assert status["last_error"] is None
    assert responses[0].is_success, responses[0].text


def test_a_sync_that_waited_its_turn_reacts_to_the_tasks_the_one_before_it_added(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 1, "quick one")
    second = Thread(target=lambda: sync(client, project["id"]))

    def overlap() -> None:
        github.close_issue(REPO, 1)
        second.start()
        second.join(timeout=0.5)

    github.during_fetch = overlap

    sync(client, project["id"])
    second.join(timeout=10)

    state = board(client, project["id"])
    assert state["later"] == []
    assert titles(state["done"]) == ["quick one"]
