"""Project picks of Workflow per Track, and `▷ Run` beginning the one a Task's Track calls for."""

from pathlib import Path

from fastapi.testclient import TestClient
from run_helpers import dispatch, get_run, local_approval
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import CHANGES_FILES, minimal, write_workflow

NO_PICKS = {"triage": None, "trivial": None, "small": None, "large": None}


def pick(client: TestClient, project_id: int, **picks: str | None):
    return client.patch(f"/api/projects/{project_id}", json={"track_workflows": picks})


def track_run(client: TestClient, task_id: int, model: str | None = None):
    body = {} if model is None else {"model": model}
    approved = track_approval(client, task_id)
    if approved is not None:
        body["approved"] = approved
    return client.post(f"/api/tasks/{task_id}/track-run", json=body)


def track_approval(client: TestClient, task_id: int) -> dict | None:
    """What cdeck's pages send: the text of the Workflow picked for the Task, if it is Local."""
    task = client.get(f"/api/tasks/{task_id}").json()
    if task["issue_number"] is not None:
        return None
    picks = client.get(f"/api/projects/{task['project_id']}/track-picks").json()
    pick = next(p for p in picks if p["task_id"] == task_id)
    if pick["workflow_id"] is None:
        return None
    return local_approval(client, task_id, pick["workflow_id"])


def set_track(client: TestClient, task_id: int, track: str | None, reason: str | None = None):
    body = {"track": track, "reason": reason}
    assert client.put(f"/api/tasks/{task_id}/track", json=body).status_code == 200


def refusal_of(client: TestClient, project_id: int, task_id: int) -> dict:
    [found] = [
        r
        for r in client.get(f"/api/projects/{project_id}/track-picks").json()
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


def test_run_with_a_model_stores_it_on_the_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine")
    pick(client, project["id"], triage="tri")
    task = make_task(client, project["id"])

    response = track_run(client, task["id"], "sonnet")

    assert response.status_code == 201, response.text
    assert response.json()["model"] == "sonnet"
    assert get_run(client, response.json()["id"])["model"] == "sonnet"


def test_run_without_a_model_leaves_the_runs_model_unset(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine")
    pick(client, project["id"], triage="tri")
    task = make_task(client, project["id"])

    assert track_run(client, task["id"]).json()["model"] is None


def test_run_with_a_model_the_agent_does_not_offer_is_refused_and_begins_no_run(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine")
    pick(client, project["id"], triage="tri")
    task = make_task(client, project["id"])

    response = track_run(client, task["id"], "gpt-9")

    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "unknown_model"
    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []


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

    created = dispatch(client, task["id"], "any")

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
    assert (
        refusal_of(client, project["id"], task["id"])["refusal_reason"] == refused.json()["message"]
    )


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
    assert refusal_of(client, project["id"], task["id"])["workflow_id"] is None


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
    assert refusal_of(client, project["id"], task["id"])["refusal_reason"]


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
    assert "Parallel Sessions" in refusal_of(client, project["id"], task["id"])["refusal_reason"]


def test_a_usable_pick_reads_as_runnable_with_the_workflow_and_its_name(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "tri", "mine", name="Triage it")
    pick(client, project["id"], triage="tri")
    task = make_task(client, project["id"])

    found = refusal_of(client, project["id"], task["id"])

    assert (found["workflow_id"], found["workflow_name"], found["refusal_reason"]) == (
        "tri",
        "Triage it",
        None,
    )


def project_of(client: TestClient, project_id: int) -> dict:
    [found] = [p for p in client.get("/api/projects").json() if p["id"] == project_id]
    return found


def version_of(client: TestClient, file_id: str) -> str:
    return client.get(f"/api/workflow-files/{file_id}").json()["version"]


def delete_file(client: TestClient, file_id: str):
    body = {"version": version_of(client, file_id)}
    return client.request("DELETE", f"/api/workflow-files/{file_id}", json=body)


def test_renaming_a_picked_workflow_empties_every_pick_naming_it_and_warns(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    for file_id in ("shared", "other"):
        minimal(workflows, file_id, "mine")
    assert pick(client, project["id"], triage="shared", small="shared", large="other").is_success

    body = {"new_id": "renamed", "version": version_of(client, "shared")}
    assert client.post("/api/workflow-files/shared/rename", json=body).status_code == 200

    after = project_of(client, project["id"])
    assert after["track_workflows"] == {**NO_PICKS, "large": "other"}
    warning = after["track_pick_warning"]
    assert "shared" in warning and "renamed" in warning
    assert "Triage" in warning and "small" in warning and "large" not in warning


def test_deleting_a_picked_workflow_empties_the_pick_and_warns(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "doomed", "mine")
    assert pick(client, project["id"], trivial="doomed").is_success

    assert delete_file(client, "doomed").status_code == 204

    after = project_of(client, project["id"])
    assert after["track_workflows"] == NO_PICKS
    assert "doomed" in after["track_pick_warning"] and "deleted" in after["track_pick_warning"]


def test_renaming_a_workflow_no_project_picked_leaves_projects_alone(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    for file_id in ("picked", "free"):
        minimal(workflows, file_id, "mine")
    assert pick(client, project["id"], small="picked").is_success

    body = {"new_id": "freed", "version": version_of(client, "free")}
    assert client.post("/api/workflow-files/free/rename", json=body).status_code == 200

    after = project_of(client, project["id"])
    assert after["track_workflows"]["small"] == "picked"
    assert after["track_pick_warning"] is None


def test_a_file_removed_outside_cdeck_keeps_its_pick_and_the_track_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    path = minimal(workflows, "gone", "mine")
    assert pick(client, project["id"], triage="gone").is_success
    task = make_task(client, project["id"])
    path.unlink()

    assert project_of(client, project["id"])["track_workflows"]["triage"] == "gone"
    assert project_of(client, project["id"])["track_pick_warning"] is None
    assert "no longer exists" in refusal_of(client, project["id"], task["id"])["refusal_reason"]


def test_saving_picks_again_clears_the_warning(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "doomed", "mine")
    assert pick(client, project["id"], trivial="doomed").is_success
    delete_file(client, "doomed")
    assert project_of(client, project["id"])["track_pick_warning"]

    assert pick(client, project["id"], trivial=None).is_success

    assert project_of(client, project["id"])["track_pick_warning"] is None
