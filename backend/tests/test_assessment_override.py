"""A Task's Assessment (ADR-0061), set, changed and cleared by the user over HTTP, and the Track
the Project's rules give it, which can't be set.
"""

from pathlib import Path

import stand_in_claude
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import open_and_sync
from run_helpers import TRIAGE_LOCAL, attempt_directory, dispatched, finished
from test_projects import make_project
from test_sync import REPO, make_synced_project
from test_tasks import make_task
from track_helpers import assess, pick, set_track
from workflow_helpers import minimal, write_workflow


def read(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


def a_project_with_areas(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "sm", "mine")
    areas = [{"name": "auth", "description": "Sign-in."}, {"name": "ui", "description": "Pages."}]
    assert client.patch(f"/api/projects/{project['id']}", json={"areas": areas}).is_success
    assert pick(client, project["id"], small="sm").is_success
    return project


def test_a_task_starts_untriaged(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    assert (task["kind"], task["effort"], task["areas"], task["track"]) == (None, None, [], None)
    assert (task["assessment_source"], task["assessment_reason"]) == (None, None)
    assert task["assessment_run_id"] is None


def test_the_user_sets_an_assessment_with_a_reason_recorded_as_theirs_and_the_track_follows(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project_with_areas(client, tmp_path, workflows)
    task = make_task(client, project["id"])

    response = assess(client, task["id"], "technical", "small", ["ui"], "Looks like one file")

    assert response.status_code == 200, response.text
    for found in (response.json(), read(client, task["id"])):
        assert (found["kind"], found["effort"], found["areas"]) == ("technical", "small", ["ui"])
        assert (found["assessment_source"], found["assessment_reason"]) == (
            "you",
            "Looks like one file",
        )
        assert (found["track"], found["track_place"]) == ("small", 1)
        assert found["assessment_run_id"] is None


def test_the_reason_is_optional_and_a_change_replaces_the_old_one(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = make_task(client, a_project_with_areas(client, tmp_path, workflows)["id"])
    assess(client, task["id"], reason="first thought", areas=["ui", "auth"])

    changed = assess(client, task["id"], "technical", "large").json()

    assert (changed["effort"], changed["areas"], changed["assessment_reason"]) == (
        "large",
        [],
        None,
    )
    assert changed["track"] == "default"  # nothing in the rules is for large work


def test_a_kind_an_effort_or_an_area_that_does_not_exist_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = make_task(client, a_project_with_areas(client, tmp_path, workflows)["id"])
    assess(client, task["id"], "technical", "small")

    for kind, effort, areas, reason in (
        ("poetry", "small", [], "kind_unknown"),
        ("technical", "huge", [], "effort_unknown"),
        ("technical", "small", ["finance"], "area_unknown"),
    ):
        refused = assess(client, task["id"], kind, effort, areas)
        assert (refused.status_code, refused.json()["reason"]) == (422, reason)
    assert read(client, task["id"])["effort"] == "small"


def test_the_user_clears_the_assessment_and_its_source_and_reason_go_with_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = make_task(client, a_project_with_areas(client, tmp_path, workflows)["id"])
    assess(client, task["id"], "technical", "large", ["ui"], "because")

    cleared = client.delete(f"/api/tasks/{task['id']}/assessment").json()

    assert (cleared["kind"], cleared["effort"], cleared["areas"], cleared["track"]) == (
        None,
        None,
        [],
        None,
    )
    assert (cleared["assessment_source"], cleared["assessment_reason"]) == (None, None)


def test_there_is_no_way_to_set_a_track_directly(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    for method in ("PUT", "POST", "PATCH"):
        response = client.request(method, f"/api/tasks/{task['id']}/track", json={"track": "small"})
        assert response.status_code in (404, 405)
    assert client.get("/api/tracks").status_code == 404


def test_the_assessment_and_track_are_on_the_board(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project_with_areas(client, tmp_path, workflows)
    task = make_task(client, project["id"])
    set_track(client, task["id"], "small")

    [on_board] = client.get(f"/api/projects/{project['id']}/board").json()["later"]

    assert (on_board["kind"], on_board["effort"], on_board["track"]) == (
        "technical",
        "small",
        "small",
    )
    assert on_board["assessment_source"] == "you"


def test_a_change_of_the_rules_changes_the_track_of_every_waiting_task_at_once(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = a_project_with_areas(client, tmp_path, workflows)
    minimal(workflows, "careful", "mine")
    task = make_task(client, project["id"])
    set_track(client, task["id"], "small")
    assert read(client, task["id"])["track"] == "small"

    pick(client, project["id"], small=None)

    assert read(client, task["id"])["track"] == "default"


def test_the_assessment_cannot_change_while_the_task_has_an_unfinished_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"])
    set_track(client, task["id"], "small")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, task["id"], "triage")

    refused = [
        assess(client, task["id"], "technical", "large"),
        client.delete(f"/api/tasks/{task['id']}/assessment"),
    ]
    for response in refused:
        assert (response.status_code, response.json()["reason"]) == (409, "run_unfinished")

    assert read(client, task["id"])["effort"] == "small"
    (attempt_directory(run) / "cancel").write_text("")
    finished(client, run["id"])
    assert assess(client, task["id"], "technical", "large").status_code == 200


def test_setting_an_assessment_begins_no_run(client: TestClient, tmp_path: Path) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    assess(client, task["id"], "technical", "trivial")

    assess(client, task["id"], "technical", "large", reason="bigger than it looks")

    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []


def test_a_task_that_the_rules_send_to_human_gets_the_ready_for_human_label(
    client: TestClient, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    response = assess(client, task["id"], "human", "small")

    assert response.json()["track"] == "human"
    assert [(label["name"], label["origin"]) for label in response.json()["labels"]] == [
        ("ready-for-human", "user")
    ]


def test_an_assessment_writes_nothing_to_github_and_labels_do_not_set_it(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    github.edit_issue(REPO, 1, labels=("trivial", "track:large", "human"))
    assert client.post(f"/api/projects/{project['id']}/sync").json()["last_error"] is None
    assert read(client, task["id"])["kind"] is None
    before = repr(vars(github))

    assert assess(client, task["id"], "technical", "large", reason="why").status_code == 200

    assert repr(vars(github)) == before


def test_an_unknown_task_is_not_found(client: TestClient) -> None:
    assert assess(client, 999).status_code == 404
    assert client.delete("/api/tasks/999/assessment").status_code == 404
