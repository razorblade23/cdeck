"""A Task's Track (ADR-0026), set, changed and cleared by the user over HTTP."""

from pathlib import Path

import stand_in_claude
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import open_and_sync
from run_helpers import TRIAGE_LOCAL, attempt_directory, dispatched, finished
from test_projects import make_project
from test_sync import REPO, make_synced_project
from test_tasks import make_task
from workflow_helpers import write_workflow


def override(client: TestClient, task_id: int, track: str | None, reason: str | None = None):
    body: dict = {"track": track}
    if reason is not None:
        body["reason"] = reason
    return client.put(f"/api/tasks/{task_id}/track", json=body)


def read(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


def test_a_task_starts_untriaged(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    assert (task["track"], task["track_source"], task["track_reason"]) == (None, None, None)
    assert task["track_run_id"] is None


def test_the_user_sets_a_track_with_a_reason_recorded_as_theirs(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    response = override(client, task["id"], "small", "Looks like one file")

    assert response.status_code == 200, response.text
    for found in (response.json(), read(client, task["id"])):
        assert (found["track"], found["track_source"], found["track_reason"]) == (
            "small",
            "override",
            "Looks like one file",
        )
        assert found["track_run_id"] is None


def test_the_reason_is_optional_and_a_change_replaces_the_old_one(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    override(client, task["id"], "small", "first thought")

    changed = override(client, task["id"], "large").json()

    assert (changed["track"], changed["track_source"], changed["track_reason"]) == (
        "large",
        "override",
        None,
    )


def test_every_track_can_be_set_and_an_unknown_one_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    for track in ("trivial", "small", "large", "human"):
        assert override(client, task["id"], track).json()["track"] == track
    assert override(client, task["id"], "huge").status_code == 422
    assert read(client, task["id"])["track"] == "human"


def test_the_user_clears_a_track_and_its_source_and_reason_go_with_it(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    override(client, task["id"], "large", "because")

    cleared = override(client, task["id"], None, "ignored").json()

    assert (cleared["track"], cleared["track_source"], cleared["track_reason"]) == (
        None,
        None,
        None,
    )


def test_the_track_is_on_the_board(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    override(client, task["id"], "trivial")

    [on_board] = client.get(f"/api/projects/{pid}/board").json()["later"]

    assert (on_board["track"], on_board["track_source"]) == ("trivial", "override")


def test_the_track_cannot_change_while_the_task_has_an_unfinished_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"])
    override(client, task["id"], "small")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, task["id"], "triage")

    for track in ("large", None):
        refused = override(client, task["id"], track)
        assert (refused.status_code, refused.json()["reason"]) == (409, "run_unfinished")

    assert read(client, task["id"])["track"] == "small"
    (attempt_directory(run) / "cancel").write_text("")
    finished(client, run["id"])
    assert override(client, task["id"], "large").status_code == 200


def test_an_override_begins_no_run_even_when_it_moves_up(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    override(client, task["id"], "trivial")

    override(client, task["id"], "large", "bigger than it looks")

    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []


def test_an_override_writes_nothing_to_github_and_labels_do_not_set_the_track(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    github.edit_issue(REPO, 1, labels=("trivial", "track:large", "human"))
    assert client.post(f"/api/projects/{project['id']}/sync").json()["last_error"] is None
    assert read(client, task["id"])["track"] is None
    before = repr(vars(github))

    assert override(client, task["id"], "large", "why").status_code == 200

    assert repr(vars(github)) == before


def test_an_unknown_task_is_not_found(client: TestClient) -> None:
    assert override(client, 999, "small").status_code == 404
