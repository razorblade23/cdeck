"""Files attached to a Task without a Session, as the form for a new Task does: kept for the Task,
named in its body, and readable by the Agent steps of its own Runs. With a fake Session host.
"""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import TRIAGE_LOCAL, attempt_directory, dispatched, finished
from test_agent_step_runs import succeeds
from test_projects import make_project
from test_sync import REPO, make_synced_project, sync
from test_tasks import make_task
from test_terminal_files import PDF, app_client, kept  # noqa: F401
from test_terminal_images import LIMIT, PNG
from workflow_helpers import write_workflow

from cdeck.workflows import records
from cdeck.workflows.read_paths import ReadPathPolicy


def attach(
    client: TestClient,
    task_id: int,
    content: bytes = PDF,
    name: str = "report.pdf",
    headers: dict[str, str] | None = None,
):
    return client.post(
        f"/api/tasks/{task_id}/files", params={"name": name}, content=content, headers=headers
    )


def body_of(client: TestClient, task_id: int) -> str | None:
    return client.get(f"/api/tasks/{task_id}").json()["body"]


def refused(response, session_host: FakeSessionHost) -> tuple[int, str]:
    """The status and reason of a refusal, which has kept nothing."""
    assert session_host.files == []
    assert response.json()["message"]
    return response.status_code, response.json()["reason"]


@pytest.fixture
def project(client: TestClient, tmp_path: Path) -> dict:
    return make_project(client, tmp_path)


@pytest.fixture
def task_id(client: TestClient, project: dict) -> int:
    return make_task(client, project["id"], "a")["id"]


@pytest.mark.parametrize("content", [PDF, PNG, b"a,b\n1,2\n", b""], ids=["pdf", "png", "csv", "0"])
def test_a_file_of_any_type_is_kept_for_the_task_and_is_the_body_of_one_without(
    client: TestClient, session_host: FakeSessionHost, task_id: int, content: bytes
) -> None:
    assert attach(client, task_id, content).status_code == 204

    [file] = session_host.files
    assert file.content == content
    assert (session_host.images, session_host.pastes) == ([], [])
    assert body_of(client, task_id) == f"Attached file: `{file.path}`"


def test_files_are_added_to_the_body_in_order_each_a_paragraph_of_its_own(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task_id = make_task(client, project["id"], "a", body="What to do.\n")["id"]

    attach(client, task_id, name="one.log")
    attach(client, task_id, name="two.log")

    one, two = (file.path for file in session_host.files)
    assert (one.rpartition("/")[2], two.rpartition("/")[2]) == ("one.log", "two.log")
    assert body_of(client, task_id) == (
        f"What to do.\n\nAttached file: `{one}`\n\nAttached file: `{two}`"
    )


def test_a_file_gets_a_safe_name_and_a_number_if_it_is_taken(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    attach(client, task_id, name="../.My `notes`.txt")
    attach(client, task_id, name="../.My `notes`.txt")

    names = [file.path.rpartition("/")[2] for file in session_host.files]
    assert names == ["-.My--notes-.txt", "-.My--notes--2.txt"]


def test_text_saved_while_the_file_is_written_is_kept(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    """Nothing is locked meanwhile, and the body is read afresh after it."""
    session_host.during_save = lambda: client.patch(f"/api/tasks/{task_id}", json={"body": "New."})

    assert attach(client, task_id).status_code == 204

    assert (body_of(client, task_id) or "").startswith("New.\n\nAttached file: `")


def test_a_file_at_the_limit_is_taken_and_one_over_it_refused(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    response = attach(client, task_id, b"x" * (LIMIT + 1))
    assert refused(response, session_host) == (422, "file_too_large")
    assert response.json()["message"] == "Files can be at most 30 MB."
    assert body_of(client, task_id) is None

    assert attach(client, task_id, b"x" * LIMIT).status_code == 204


def test_an_agent_may_not_attach_a_file(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    response = attach(client, task_id, headers={"X-Cdeck-Author": "agent"})

    assert refused(response, session_host) == (403, "agent_forbidden")


def test_a_missing_task_is_refused(client: TestClient, session_host: FakeSessionHost) -> None:
    assert refused(attach(client, 404), session_host) == (404, "task_not_found")


def test_a_linked_task_is_refused(
    client: TestClient, session_host: FakeSessionHost, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 7, "From GitHub")
    sync(client, project["id"])
    [task] = client.get(f"/api/projects/{project['id']}/tasks").json()

    assert refused(attach(client, task["id"]), session_host) == (409, "task_linked")


def test_a_task_in_done_is_refused(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    moved(client, task_id, "done")

    assert refused(attach(client, task_id), session_host) == (409, "task_done")


@pytest.mark.parametrize("change", ["done", "deleted"])
def test_a_file_is_removed_again_if_the_task_stops_taking_files_while_it_is_saved(
    client: TestClient, session_host: FakeSessionHost, task_id: int, change: str
) -> None:
    session_host.during_save = lambda: (
        moved(client, task_id, "done")
        if change == "done"
        else client.delete(f"/api/tasks/{task_id}")
    )

    expected = (409, "task_done") if change == "done" else (404, "task_not_found")
    assert refused(attach(client, task_id), session_host) == expected


def test_a_file_that_cannot_be_saved_leaves_the_body_alone(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.save_failure = "Could not save the file: No space left on device"

    response = attach(client, task_id)

    assert refused(response, session_host) == (502, "file_not_saved")
    assert "No space left" in response.json()["message"]
    assert body_of(client, task_id) is None


@pytest.mark.parametrize("end", ["done", "delete"])
def test_a_file_is_kept_until_the_task_is_in_done_or_deleted(
    app_client: TestClient,  # noqa: F811
    session_host: FakeSessionHost,
    tmp_path: Path,
    end: str,
) -> None:
    task_id = make_task(app_client, make_project(app_client, tmp_path)["id"], "a")["id"]
    attach(app_client, task_id)
    assert kept(session_host) == 1  # though it has no live Session

    if end == "done":
        moved(app_client, task_id, "done")
    else:
        assert app_client.delete(f"/api/tasks/{task_id}").status_code == 204

    assert kept(session_host) == 0


# --- what an Agent step may read ----------------------------------------------------------------


@pytest.mark.heavy
def test_a_step_is_given_the_files_of_its_own_task_only_and_whatever_the_body_says(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    with_file, other = (make_task(client, project["id"], name)["id"] for name in "ab")
    attach(client, with_file)
    [file] = session_host.files
    client.patch(f"/api/tasks/{with_file}", json={"body": None})
    client.patch(f"/api/tasks/{other}", json={"body": f"Attached file: `{file.path}`"})

    def task_files(task_id: int) -> str | None:
        succeeds(claude)
        run = finished(client, dispatched(client, task_id, "triage")["id"])
        return records.read_json(attempt_directory(run), "request.json")["task_files"]

    assert task_files(with_file) == file.path.rpartition("/")[0]
    assert task_files(other) is None


def test_a_grant_may_still_not_name_a_tasks_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    policy = ReadPathPolicy(database_file=None, agent_paths={}, runtime_paths=())

    problem = policy.problem(str(tmp_path / "data/cdeck/files" / f"{'0' * 16}-1-2026"))

    assert problem is not None and "protected" in problem
