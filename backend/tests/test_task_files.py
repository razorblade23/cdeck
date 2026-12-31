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

from cdeck.board.notes import NOTE_MAX_LENGTH
from cdeck.workflows import records
from cdeck.workflows.read_paths import ReadPathPolicy


def attach(
    client: TestClient,
    task_id: int,
    content: bytes = PDF,
    name: str = "report.pdf",
    headers: dict[str, str] | None = None,
    note_id: int | None = None,
):
    params: dict[str, str | int] = {"name": name}
    if note_id is not None:
        params["note_id"] = note_id
    return client.post(
        f"/api/tasks/{task_id}/files", params=params, content=content, headers=headers
    )


def add_note(client: TestClient, task_id: int, text: str = "See this.") -> int:
    response = client.post(f"/api/tasks/{task_id}/notes", json={"text": text})
    assert response.status_code == 201
    return response.json()["id"]


def notes_of(client: TestClient, task_id: int) -> list[dict]:
    return client.get(f"/api/tasks/{task_id}/notes").json()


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


def edit(client: TestClient, task_id: int, **fields: str | None) -> str | None:
    response = client.patch(f"/api/tasks/{task_id}", json=fields)
    assert response.status_code == 200, response.text
    return response.json()["body"]


def test_a_file_added_since_an_edit_began_is_kept_when_the_body_is_saved(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task_id = make_task(client, project["id"], "a", body="Old.")["id"]
    attach(client, task_id)

    body = edit(client, task_id, body="New.\n", body_from="Old.")

    [file] = session_host.files
    assert body == f"New.\n\nAttached file: `{file.path}`"
    assert body_of(client, task_id) == body


def test_several_files_added_since_are_kept_in_order(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    attach(client, task_id, name="one.log")
    attach(client, task_id, name="two.log")

    body = edit(client, task_id, body="New.", body_from="")

    one, two = (file.path for file in session_host.files)
    assert body == f"New.\n\nAttached file: `{one}`\n\nAttached file: `{two}`"


def test_a_file_you_removed_from_the_body_stays_removed(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task_id = make_task(client, project["id"], "a", body="Old.")["id"]
    attach(client, task_id, name="one.log")
    before = body_of(client, task_id)
    attach(client, task_id, name="two.log")

    body = edit(client, task_id, body="Old.", body_from=before)

    two = session_host.files[1].path
    assert body == f"Old.\n\nAttached file: `{two}`"


@pytest.mark.parametrize("cleared", [None, " \n"])
def test_a_cleared_body_keeps_only_the_files_added_since(
    client: TestClient, session_host: FakeSessionHost, project: dict, cleared: str | None
) -> None:
    task_id = make_task(client, project["id"], "a", body="Old.")["id"]
    attach(client, task_id)

    body = edit(client, task_id, body=cleared, body_from="Old.")

    assert body == f"Attached file: `{session_host.files[0].path}`"


def test_a_path_the_new_body_already_has_is_not_added_again(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    attach(client, task_id)
    line = f"Attached file: `{session_host.files[0].path}`"

    assert edit(client, task_id, body=f"{line}\r\n\r\nNew.", body_from="") == (
        f"{line}\r\n\r\nNew."
    )


def test_an_edit_of_the_title_alone_leaves_the_body_with_its_files(
    client: TestClient, task_id: int
) -> None:
    attach(client, task_id)
    body = body_of(client, task_id)

    assert edit(client, task_id, title="b", body_from="") == body


def test_what_the_edit_began_from_changes_nothing_alone(client: TestClient, project: dict) -> None:
    task_id = make_task(client, project["id"], "a", body="Old.")["id"]

    assert edit(client, task_id, body_from="Older.") == "Old."


def test_without_what_the_edit_began_from_the_body_is_replaced_as_is(
    client: TestClient, task_id: int
) -> None:
    attach(client, task_id)
    assert edit(client, task_id, body="New.", body_from=None) == "New."
    attach(client, task_id)
    assert edit(client, task_id, body="Newer.") == "Newer."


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


# --- files of a Note ----------------------------------------------------------------------------


def test_a_file_is_named_at_the_end_of_the_note_and_the_task_is_left_alone(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task_id = make_task(client, project["id"], "a", body="What to do.")["id"]
    note_id = add_note(client, task_id)

    assert attach(client, task_id, note_id=note_id).status_code == 204

    [file] = session_host.files
    [note] = notes_of(client, task_id)
    assert note["text"] == f"See this.\n\nAttached file: `{file.path}`"
    assert note["edited_at"] is None
    assert body_of(client, task_id) == "What to do."


def test_files_are_added_to_a_note_in_order_and_an_edit_stays_marked_as_it_was(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    note_id = add_note(client, task_id)
    other = add_note(client, task_id, "Another.")
    edited = client.patch(f"/api/notes/{note_id}", json={"text": "Edited."}).json()

    attach(client, task_id, name="one.log", note_id=note_id)
    attach(client, task_id, name="two.log", note_id=note_id)

    one, two = (file.path for file in session_host.files)
    first, second = notes_of(client, task_id)
    assert first["text"] == f"Edited.\n\nAttached file: `{one}`\n\nAttached file: `{two}`"
    assert first["edited_at"] == edited["edited_at"]
    assert (second["id"], second["text"]) == (other, "Another.")


def test_a_note_of_a_linked_task_takes_files(
    client: TestClient, session_host: FakeSessionHost, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    github.open_issue(REPO, 7, "From GitHub")
    sync(client, project["id"])
    [task] = client.get(f"/api/projects/{project['id']}/tasks").json()
    note_id = add_note(client, task["id"])

    assert attach(client, task["id"], note_id=note_id).status_code == 204

    [file] = session_host.files
    assert notes_of(client, task["id"])[0]["text"].endswith(f"Attached file: `{file.path}`")


def test_a_note_of_a_task_in_done_takes_no_file(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    note_id = add_note(client, task_id)
    moved(client, task_id, "done")

    assert refused(attach(client, task_id, note_id=note_id), session_host) == (409, "task_done")


def test_an_agent_may_not_attach_a_file_to_a_note(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    note_id = add_note(client, task_id)

    response = attach(client, task_id, note_id=note_id, headers={"X-Cdeck-Author": "agent"})

    assert refused(response, session_host) == (403, "agent_forbidden")


@pytest.mark.parametrize("whose", ["nobody's", "another Task's"])
def test_a_note_that_is_not_the_tasks_is_refused(
    client: TestClient, session_host: FakeSessionHost, project: dict, task_id: int, whose: str
) -> None:
    other = make_task(client, project["id"], "b")["id"]
    note_id = 404 if whose == "nobody's" else add_note(client, other)

    response = attach(client, task_id, note_id=note_id)

    assert refused(response, session_host) == (404, "note_not_found")
    assert [note["text"] for note in notes_of(client, other)] in ([], ["See this."])


def test_a_note_without_room_for_the_path_is_refused(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    text = "x" * NOTE_MAX_LENGTH
    note_id = add_note(client, task_id, text)

    response = attach(client, task_id, note_id=note_id)

    assert refused(response, session_host) == (422, "note_too_long")
    assert notes_of(client, task_id)[0]["text"] == text


def edit_note(client: TestClient, note_id: int, **fields: str | None) -> str:
    response = client.patch(f"/api/notes/{note_id}", json=fields)
    assert response.status_code == 200, response.text
    return response.json()["text"]


@pytest.mark.parametrize("names", [["one.log"], ["one.log", "two.log"]], ids=["one", "several"])
def test_files_added_since_an_edit_began_are_kept_when_the_note_is_saved(
    client: TestClient, session_host: FakeSessionHost, task_id: int, names: list[str]
) -> None:
    note_id = add_note(client, task_id, "Old.")
    for name in names:
        attach(client, task_id, name=name, note_id=note_id)

    text = edit_note(client, note_id, text="New.", text_from="Old.")

    lines = [f"Attached file: `{file.path}`" for file in session_host.files]
    assert len(lines) == len(names)
    assert text == "\n\n".join(["New.", *lines])
    assert notes_of(client, task_id)[0]["text"] == text


def test_a_path_you_removed_from_the_note_stays_removed_and_a_newer_one_is_kept(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    note_id = add_note(client, task_id, "Old.")
    attach(client, task_id, name="one.log", note_id=note_id)
    begun_from = notes_of(client, task_id)[0]["text"]
    attach(client, task_id, name="two.log", note_id=note_id)

    text = edit_note(client, note_id, text="New.", text_from=begun_from)

    assert text == f"New.\n\nAttached file: `{session_host.files[1].path}`"


def test_a_path_the_new_note_already_has_is_not_added_again(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    note_id = add_note(client, task_id, "Old.")
    attach(client, task_id, note_id=note_id)
    typed = f"Attached file: `{session_host.files[0].path}`\n\nNew."

    assert edit_note(client, note_id, text=typed, text_from="Old.") == typed


@pytest.mark.parametrize("fields", [{}, {"text_from": None}], ids=["absent", "null"])
def test_without_what_the_edit_began_from_the_note_is_replaced_as_is(
    client: TestClient, task_id: int, fields: dict
) -> None:
    note_id = add_note(client, task_id, "Old.")
    attach(client, task_id, note_id=note_id)

    assert edit_note(client, note_id, text="New.", **fields) == "New."


def test_a_note_the_kept_paths_would_make_too_long_is_left_as_it_was(
    client: TestClient, task_id: int
) -> None:
    note_id = add_note(client, task_id, "Old.")
    attach(client, task_id, note_id=note_id)
    before = notes_of(client, task_id)[0]

    body = {"text": "x" * NOTE_MAX_LENGTH, "text_from": "Old."}
    response = client.patch(f"/api/notes/{note_id}", json=body)

    assert response.status_code == 422
    assert response.json()["reason"] == "note_too_long"
    assert "added to it meanwhile" in response.json()["message"]
    assert notes_of(client, task_id)[0] == before


@pytest.mark.parametrize("change", ["done", "deleted"])
def test_a_file_is_removed_again_if_the_note_stops_taking_files_while_it_is_saved(
    client: TestClient, session_host: FakeSessionHost, task_id: int, change: str
) -> None:
    note_id = add_note(client, task_id)
    session_host.during_save = lambda: (
        moved(client, task_id, "done")
        if change == "done"
        else client.delete(f"/api/notes/{note_id}")
    )

    expected = (409, "task_done") if change == "done" else (404, "note_not_found")
    assert refused(attach(client, task_id, note_id=note_id), session_host) == expected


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
