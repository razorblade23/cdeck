"""Notes on a Task, over HTTP."""

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import open_and_sync
from task_ids import forget_the_task_sequence
from test_tasks import make_task

from cdeck.board.notes import NOTE_MAX_LENGTH

AGENT = {"X-Cdeck-Author": "agent"}


def add(client: TestClient, task_id: int, text: str = "hello", **kwargs):
    return client.post(f"/api/tasks/{task_id}/notes", json={"text": text}, **kwargs)


def notes_of(client: TestClient, task_id: int) -> list[dict]:
    response = client.get(f"/api/tasks/{task_id}/notes")
    assert response.status_code == 200, response.text
    return response.json()


def test_you_can_add_a_note_and_it_is_yours_with_a_time(client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"])

    response = add(client, task["id"], "  **look**  ")

    assert response.status_code == 201, response.text
    note = response.json()
    assert note["author"] == "user"
    assert note["text"] == "**look**"
    assert note["created_at"] and note["edited_at"] is None
    assert notes_of(client, task["id"]) == [note]


def test_an_agent_may_add_a_note_marked_as_its_own(client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"])

    response = add(client, task["id"], "from me", headers=AGENT)

    assert response.status_code == 201
    assert response.json()["author"] == "agent"


def test_notes_come_oldest_first(client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"])
    for text in ["one", "two", "three"]:
        add(client, task["id"], text)

    assert [n["text"] for n in notes_of(client, task["id"])] == ["one", "two", "three"]


def test_editing_keeps_author_and_place_and_records_when(client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"])
    first = add(client, task["id"], "one", headers=AGENT).json()
    add(client, task["id"], "two")

    response = client.patch(f"/api/notes/{first['id']}", json={"text": "uno"})

    assert response.status_code == 200, response.text
    edited = response.json()
    assert edited["text"] == "uno"
    assert edited["author"] == "agent"
    assert edited["created_at"] == first["created_at"]
    assert edited["edited_at"] is not None
    assert [n["text"] for n in notes_of(client, task["id"])] == ["uno", "two"]


def test_you_can_delete_a_note(client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"])
    note = add(client, task["id"]).json()

    assert client.delete(f"/api/notes/{note['id']}").status_code == 204

    assert notes_of(client, task["id"]) == []
    assert client.delete(f"/api/notes/{note['id']}").status_code == 404


def test_an_agent_may_neither_edit_nor_delete_a_note_and_is_told_why(
    client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"])
    note = add(client, task["id"], headers=AGENT).json()

    edit = client.patch(f"/api/notes/{note['id']}", json={"text": "x"}, headers=AGENT)
    delete = client.delete(f"/api/notes/{note['id']}", headers=AGENT)

    for response in (edit, delete):
        assert response.status_code == 403
        assert response.json()["reason"] == "agent_forbidden"
        assert response.json()["message"].startswith("An Agent may not ")
    assert notes_of(client, task["id"])[0]["text"] == "hello"


def test_blank_text_is_refused(client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"])
    note = add(client, task["id"]).json()

    assert add(client, task["id"], "  ").status_code == 422
    assert client.patch(f"/api/notes/{note['id']}", json={"text": ""}).status_code == 422


def test_a_missing_task_or_note_is_not_found(client: TestClient) -> None:
    assert client.get("/api/tasks/99/notes").status_code == 404
    assert add(client, 99).status_code == 404
    assert client.patch("/api/notes/99", json={"text": "x"}).status_code == 404


def test_notes_go_with_a_deleted_task(client: TestClient, project: dict) -> None:
    task = make_task(client, project["id"])
    add(client, task["id"])

    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204

    forget_the_task_sequence(client)
    other = make_task(client, project["id"])
    assert other["id"] == task["id"]
    assert notes_of(client, other["id"]) == []


def test_notes_survive_an_unlink_and_never_reach_github(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 7)
    add(client, task["id"], "private")
    comments_before = github.comments(project["github_repo"], 7).visible

    cleared = client.patch(f"/api/projects/{project['id']}", json={"github_repo": None})

    assert cleared.status_code == 200, cleared.text
    assert [n["text"] for n in notes_of(client, task["id"])] == ["private"]
    assert github.comments(project["github_repo"], 7).visible == comments_before


def test_a_note_may_be_as_long_as_the_limit_on_add_and_on_edit(
    client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"])
    longest = "x" * NOTE_MAX_LENGTH

    added = add(client, task["id"], longest)
    assert added.status_code == 201, added.text
    edited = client.patch(f"/api/notes/{added.json()['id']}", json={"text": "y" * NOTE_MAX_LENGTH})

    assert edited.status_code == 200, edited.text
    assert [n["text"] for n in notes_of(client, task["id"])] == ["y" * NOTE_MAX_LENGTH]


def test_a_note_one_character_over_the_limit_is_refused_and_changes_nothing(
    client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"])
    note = add(client, task["id"], "short").json()
    too_long = "x" * (NOTE_MAX_LENGTH + 1)

    added = add(client, task["id"], too_long)
    edited = client.patch(f"/api/notes/{note['id']}", json={"text": too_long})

    for response in (added, edited):
        assert response.status_code == 422
        assert response.json()["reason"] == "note_too_long"
        assert response.json()["message"] == "A Note takes at most 200,000 characters."
    assert [n["text"] for n in notes_of(client, task["id"])] == ["short"]
