"""Project picks of Workflow per Track, and `▷ Run` beginning the one a Task's Track calls for."""

from pathlib import Path

from fastapi.testclient import TestClient
from run_helpers import get_run
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import CHANGES_FILES, minimal, write_workflow

NO_PICKS = {"triage": None, "trivial": None, "small": None, "large": None}


def pick(client: TestClient, project_id: int, **picks: str | None):
    return client.patch(f"/api/projects/{project_id}", json={"track_workflows": picks})


def track_run(client: TestClient, task_id: int):
    return client.post(f"/api/tasks/{task_id}/track-run", json={})


def set_track(client: TestClient, task_id: int, track: str | None, reason: str | None = None):
    body = {"track": track, "reason": reason}
    assert client.put(f"/api/tasks/{task_id}/track", json=body).status_code == 200


def blocked(client: TestClient, project_id: int, task_id: int) -> dict:
    [found] = [
        r
        for r in client.get(f"/api/projects/{project_id}/track-runs").json()
        if r["task_id"] == task_id
    ]
    return found


def test_a_project_has_no_picks_until_it_sets_them(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert project["track_workflows"] == NO_PICKS


def test_the_four_picks_are_set_through_the_patch_and_read_back_together(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    for file_id in ("tri", "one", "two", "three"):
        minimal(workflows, file_id, "mine")

    response = pick(client, project["id"], triage="tri", trivial="one", small="two", large="three")

    assert response.status_code == 200, response.text
    expected = {"triage": "tri", "trivial": "one", "small": "two", "large": "three"}
    assert response.json()["track_workflows"] == expected
    [listed] = [p for p in client.get("/api/projects").json() if p["id"] == project["id"]]
    assert listed["track_workflows"] == expected


def test_setting_one_pick_leaves_the_others_and_null_clears_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine")
    minimal(workflows, "one", "mine")
    pick(client, project["id"], triage="tri", trivial="one")

    cleared = pick(client, project["id"], trivial=None).json()["track_workflows"]

    assert cleared == {**NO_PICKS, "triage": "tri"}


def test_a_pick_must_be_a_workflow_that_names_the_project(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    other_dir = tmp_path / "x"
    other_dir.mkdir()
    make_project(client, other_dir, "other")
    minimal(workflows, "elsewhere", "other")

    for file_id in ("elsewhere", "nothing"):
        response = pick(client, project["id"], small=file_id)
        assert response.status_code == 422, response.text
    [listed] = [p for p in client.get("/api/projects").json() if p["id"] == project["id"]]
    assert listed["track_workflows"] == NO_PICKS


def test_run_begins_the_workflow_picked_for_the_tasks_track(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine")
    minimal(workflows, "sm", "mine")
    pick(client, project["id"], triage="tri", small="sm")
    task = make_task(client, project["id"])
    set_track(client, task["id"], "small", "one file")

    response = track_run(client, task["id"])

    assert response.status_code == 201, response.text
    run = response.json()
    assert (run["workflow_id"], run["track"], run["track_source"], run["track_reason"]) == (
        "sm",
        "small",
        "override",
        "one file",
    )


def test_run_on_an_untriaged_task_begins_triage_and_records_no_track(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine")
    pick(client, project["id"], triage="tri")
    task = make_task(client, project["id"])

    run = track_run(client, task["id"]).json()

    assert run["workflow_id"] == "tri"
    assert (run["track"], run["track_source"], run["track_reason"]) == (None, None, None)


def test_every_run_records_the_track_it_runs_under_even_one_dispatched_by_hand(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "any", "mine")
    task = make_task(client, project["id"])
    set_track(client, task["id"], "large")

    created = client.post(f"/api/tasks/{task['id']}/runs", json={"workflow_id": "any"})

    assert created.status_code == 201, created.text
    run = get_run(client, created.json()["id"])
    assert (run["track"], run["track_source"]) == ("large", "override")


def test_human_refuses_a_run_with_a_reason(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine")
    pick(client, project["id"], triage="tri")
    task = make_task(client, project["id"])
    set_track(client, task["id"], "human")

    refused = track_run(client, task["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "track_human")
    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []
    assert blocked(client, project["id"], task["id"])["blocked_reason"] == refused.json()["message"]


def test_an_empty_pick_refuses_with_no_fallback_to_another_workflow(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine")
    pick(client, project["id"], triage="tri")
    task = make_task(client, project["id"])
    set_track(client, task["id"], "small")

    refused = track_run(client, task["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "track_no_pick")
    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []
    assert blocked(client, project["id"], task["id"])["workflow_id"] is None


def test_an_untriaged_task_is_refused_when_triage_has_no_pick(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])

    refused = track_run(client, task["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "track_no_pick")


def test_a_pick_is_checked_again_when_a_run_would_begin(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    path = minimal(workflows, "sm", "mine")
    pick(client, project["id"], small="sm")
    task = make_task(client, project["id"])
    set_track(client, task["id"], "small")

    path.write_text("version: 1\nprojects: [mine]\nsteps: nonsense\n")
    invalid = track_run(client, task["id"])
    minimal(workflows, "sm", "other")  # valid, but no longer names the Project
    unnamed = track_run(client, task["id"])
    path.unlink()
    gone = track_run(client, task["id"])

    for refused in (invalid, unnamed, gone):
        assert (refused.status_code, refused.json()["reason"]) == (409, "track_pick_unusable")
    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []
    assert blocked(client, project["id"], task["id"])["blocked_reason"]


def test_a_pick_the_task_cannot_use_is_blocked_with_the_reason(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")  # Parallel Sessions are off
    write_workflow(workflows, "build", CHANGES_FILES, projects="mine")
    pick(client, project["id"], small="build")
    task = make_task(client, project["id"])
    set_track(client, task["id"], "small")

    refused = track_run(client, task["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "track_pick_unusable")
    assert "Parallel Sessions" in blocked(client, project["id"], task["id"])["blocked_reason"]


def test_a_usable_pick_reads_as_runnable_with_the_workflow_and_its_name(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine", name="Triage it")
    pick(client, project["id"], triage="tri")
    task = make_task(client, project["id"])

    found = blocked(client, project["id"], task["id"])

    assert (found["workflow_id"], found["workflow_name"], found["blocked_reason"]) == (
        "tri",
        "Triage it",
        None,
    )
