"""A Note's Category and Superseded mark (ADR-0084), over HTTP."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session
from test_notes import AGENT, add, notes_of
from test_projects import make_project
from test_tasks import make_task

from cdeck.board import notes
from cdeck.board.authors import Author
from cdeck.note_category import CATEGORIES

ANYONES = ("spec", "brief", "decision", "research", "report", "triage")


def note(client: TestClient, task_id: int, text: str = "hello", *, agent=False, **extra) -> dict:
    response = client.post(
        f"/api/tasks/{task_id}/notes",
        json={"text": text, **extra},
        headers=AGENT if agent else {},
    )
    assert response.status_code == 201, response.text
    return response.json()


def mark(client: TestClient, note_id: int, *, agent=False, **body):
    return client.patch(f"/api/notes/{note_id}/mark", json=body, headers=AGENT if agent else {})


def read(client: TestClient, note_id: int) -> dict:
    response = client.get(f"/api/notes/{note_id}")
    assert response.status_code == 200, response.text
    return response.json()


def refused(response, reason: str, status: int = 409) -> str:
    assert response.status_code == status, response.text
    assert response.json()["reason"] == reason
    return response.json()["message"]


@pytest.fixture
def task(client: TestClient, project: dict) -> dict:
    return make_task(client, project["id"])


def test_the_list_of_categories() -> None:
    assert (*ANYONES, "continuation", "carry-over") == CATEGORIES


def test_a_note_without_a_category_is_plain_and_current(client: TestClient, task: dict) -> None:
    added = add(client, task["id"]).json()

    assert (added["category"], added["superseded"], added["supersedes"]) == (None, None, [])


@pytest.mark.parametrize("category", ANYONES)
def test_anyone_gives_a_note_a_category(client: TestClient, task: dict, category: str) -> None:
    assert note(client, task["id"], category=category)["category"] == category
    assert note(client, task["id"], category=category, agent=True)["category"] == category


def test_plain_is_no_category(client: TestClient, task: dict) -> None:
    assert note(client, task["id"], category="plain")["category"] is None


def test_an_unknown_category_is_refused(client: TestClient, task: dict) -> None:
    response = client.post(f"/api/tasks/{task['id']}/notes", json={"text": "x", "category": "idea"})

    assert response.status_code == 422
    assert notes_of(client, task["id"]) == []


@pytest.mark.parametrize("category", ["continuation", "carry-over"])
@pytest.mark.parametrize("headers", [{}, AGENT])
def test_only_cdeck_gives_its_own_categories(
    client: TestClient, task: dict, category: str, headers: dict
) -> None:
    url = f"/api/tasks/{task['id']}/notes"

    added = client.post(url, json={"text": "x", "category": category}, headers=headers)
    refused(added, "note_category_cdeck_only")
    assert notes_of(client, task["id"]) == []

    one = note(client, task["id"], agent=True)
    marked = client.patch(
        f"/api/notes/{one['id']}/mark", json={"category": category}, headers=headers
    )
    refused(marked, "note_category_cdeck_only")


def test_you_may_change_the_category_of_any_note(client: TestClient, task: dict) -> None:
    for agent in (False, True):
        one = note(client, task["id"], category="spec", agent=agent)

        assert mark(client, one["id"], category="brief").json()["category"] == "brief"
        assert mark(client, one["id"], category="plain").json()["category"] is None


def test_an_agent_changes_only_the_category_of_an_agents_note(
    client: TestClient, task: dict
) -> None:
    yours = note(client, task["id"])
    its = note(client, task["id"], agent=True)

    assert mark(client, its["id"], category="report", agent=True).status_code == 200
    message = refused(
        mark(client, yours["id"], category="spec", agent=True), "agent_forbidden", 403
    )
    assert message.startswith("An Agent may not ")
    assert read(client, yours["id"])["category"] is None


def test_editing_sets_a_category_and_alone_does_not_make_the_note_edited(
    client: TestClient, task: dict
) -> None:
    one = note(client, task["id"], "same", agent=True)
    url = f"/api/notes/{one['id']}"

    only = client.patch(url, json={"text": "same", "category": "spec"}).json()
    assert (only["category"], only["edited_at"]) == ("spec", None)

    both = client.patch(url, json={"text": "other", "category": "plain"}).json()
    assert (both["category"], both["text"]) == (None, "other")
    assert both["edited_at"] is not None


def test_marking_changes_nothing_else_and_says_who_and_when(client: TestClient, task: dict) -> None:
    old = note(client, task["id"], "old")
    new = note(client, task["id"], "new")

    marked = mark(client, old["id"], superseded_by_note_id=new["id"], category="spec").json()

    assert {k: marked[k] for k in ("text", "author", "created_at", "edited_at")} == {
        k: old[k] for k in ("text", "author", "created_at", "edited_at")
    }
    assert marked["superseded"]["note_id"] == new["id"]
    assert marked["superseded"]["task_number"] == task["number"]
    assert marked["superseded"]["marked_by"] == "user"
    assert marked["superseded"]["marked_at"]
    assert read(client, new["id"])["supersedes"] == [
        {"note_id": old["id"], "task_id": task["id"], "task_number": task["number"]}
    ]

    current = mark(client, old["id"], current=True).json()
    assert current["superseded"] is None and current["edited_at"] is None


def test_marking_a_superseded_note_anew_keeps_since_when_it_has_been_superseded(
    client: TestClient, task: dict
) -> None:
    old = note(client, task["id"], "old", agent=True)
    first = note(client, task["id"], "first", agent=True)
    second = note(client, task["id"], "second", agent=True)
    since = mark(client, old["id"], agent=True, superseded_by_note_id=first["id"]).json()

    anew = mark(client, old["id"], superseded_by_note_id=second["id"]).json()["superseded"]

    assert (anew["note_id"], anew["marked_by"]) == (second["id"], "user")
    assert anew["marked_at"] == since["superseded"]["marked_at"]

    mark(client, old["id"], current=True)
    again = mark(client, old["id"], superseded_by_note_id=first["id"]).json()["superseded"]
    assert again["marked_at"] > since["superseded"]["marked_at"]


def test_a_task_supersedes_a_note(client: TestClient, project: dict, task: dict) -> None:
    other = make_task(client, project["id"], "other")
    one = note(client, task["id"])

    found = mark(client, one["id"], superseded_by_task_id=other["id"]).json()["superseded"]

    assert (found["note_id"], found["task_id"], found["task_number"]) == (
        None,
        other["id"],
        other["number"],
    )


def test_the_marks_that_are_refused(
    client: TestClient, project: dict, task: dict, tmp_path
) -> None:
    directory = tmp_path / "elsewhere"
    directory.mkdir()
    far = make_task(client, make_project(client, directory, "beta")["id"])
    one, two, three = (note(client, task["id"], text) for text in ("a", "b", "c"))
    far_note = note(client, far["id"])

    refused(mark(client, one["id"], superseded_by_note_id=one["id"]), "note_superseded_by_itself")
    refused(
        mark(client, one["id"], superseded_by_task_id=task["id"]), "note_superseded_by_own_task"
    )
    refused(
        mark(client, one["id"], superseded_by_note_id=far_note["id"]),
        "note_superseded_other_project",
    )
    refused(
        mark(client, one["id"], superseded_by_task_id=far["id"]), "note_superseded_other_project"
    )
    assert mark(client, one["id"], superseded_by_note_id=two["id"]).status_code == 200
    assert mark(client, two["id"], superseded_by_note_id=three["id"]).status_code == 200
    refused(mark(client, three["id"], superseded_by_note_id=one["id"]), "note_mark_circle")
    refused(mark(client, one["id"], superseded_by_note_id=999), "note_not_found", 404)
    refused(mark(client, one["id"], superseded_by_task_id=999), "task_not_found", 404)
    refused(mark(client, one["id"]), "note_mark_nothing", 422)
    refused(mark(client, one["id"], current=True, superseded_by_note_id=2), "note_mark_target", 422)
    assert read(client, three["id"])["superseded"] is None


def test_an_agent_marks_only_what_is_not_yours(client: TestClient, task: dict) -> None:
    yours = note(client, task["id"])
    its = note(client, task["id"], agent=True)
    newer = note(client, task["id"], agent=True)
    newest = note(client, task["id"], agent=True)

    refused(
        mark(client, yours["id"], superseded_by_note_id=its["id"], agent=True),
        "agent_forbidden",
        403,
    )
    assert mark(client, its["id"], superseded_by_note_id=newer["id"], agent=True).status_code == 200
    assert (
        mark(client, its["id"], superseded_by_note_id=newest["id"], agent=True).status_code == 200
    )
    assert mark(client, its["id"], current=True, agent=True).status_code == 200

    # A mark of yours is neither undone nor pointed elsewhere.
    mark(client, its["id"], superseded_by_note_id=newer["id"])
    for body in ({"current": True}, {"superseded_by_note_id": newest["id"]}):
        refused(mark(client, its["id"], agent=True, **body), "agent_forbidden", 403)
    assert read(client, its["id"])["superseded"]["note_id"] == newer["id"]


def test_a_note_is_added_superseding_others(client: TestClient, task: dict) -> None:
    one, two = note(client, task["id"], agent=True), note(client, task["id"], agent=True)

    new = note(client, task["id"], supersedes=[one["id"], two["id"]], agent=True)

    assert [old["note_id"] for old in new["supersedes"]] == [one["id"], two["id"]]
    assert read(client, one["id"])["superseded"]["marked_by"] == "agent"


@pytest.mark.parametrize("bad", ["yours", "missing"])
def test_if_one_cannot_be_marked_nothing_is_saved(client: TestClient, task: dict, bad: str) -> None:
    its = note(client, task["id"], agent=True)
    refused_id = note(client, task["id"])["id"] if bad == "yours" else 999

    response = client.post(
        f"/api/tasks/{task['id']}/notes",
        json={"text": "new", "supersedes": [its["id"], refused_id]},
        headers=AGENT,
    )

    assert response.status_code == (403 if bad == "yours" else 404), response.text
    assert "new" not in [n["text"] for n in notes_of(client, task["id"])]
    assert read(client, its["id"])["superseded"] is None


def test_deleting_the_superseding_note_makes_the_others_current(
    client: TestClient, task: dict
) -> None:
    old, new = note(client, task["id"]), note(client, task["id"])
    mark(client, old["id"], superseded_by_note_id=new["id"])

    assert client.delete(f"/api/notes/{new['id']}").status_code == 204

    assert read(client, old["id"])["superseded"] is None


@pytest.mark.parametrize("children", ["keep", "delete"])
def test_deleting_a_task_makes_what_it_superseded_current(
    client: TestClient, project: dict, task: dict, children: str
) -> None:
    parent = make_task(client, project["id"], "parent")
    child = make_task(client, project["id"], "child", parent_id=parent["id"])
    by_parent, by_parents_note, by_child, by_childs_note = (
        note(client, task["id"], text) for text in "abcd"
    )
    on_parent, on_child = note(client, parent["id"]), note(client, child["id"])
    mark(client, by_parent["id"], superseded_by_task_id=parent["id"])
    mark(client, by_parents_note["id"], superseded_by_note_id=on_parent["id"])
    mark(client, by_child["id"], superseded_by_task_id=child["id"])
    mark(client, by_childs_note["id"], superseded_by_note_id=on_child["id"])

    coming = client.get(f"/api/tasks/{parent['id']}/notes-coming-back").json()
    assert [n["note_id"] for n in coming["keep"]] == [by_parent["id"], by_parents_note["id"]]
    assert [n["note_id"] for n in coming["delete"]] == [
        n["id"] for n in (by_parent, by_parents_note, by_child, by_childs_note)
    ]
    assert coming["keep"][0]["task_number"] == task["number"]

    url = f"/api/tasks/{parent['id']}?children={children}"
    assert client.delete(url).status_code == 204

    current = [n["id"] for n in notes_of(client, task["id"]) if n["superseded"] is None]
    assert current == [n["note_id"] for n in coming[children]]


def test_a_new_continuation_note_supersedes_the_earlier_current_ones(
    client: TestClient, task: dict
) -> None:
    engine: Engine = client.app.state.engine  # type: ignore[attr-defined]
    plain = note(client, task["id"], agent=True)
    with Session(engine) as db:
        first = notes.add_continuation_note(db, task["id"], "# Continuation Note\n\none").id
        second = notes.add_continuation_note(db, task["id"], "# Continuation Note\n\ntwo").id
        third = notes.add_continuation_note(db, task["id"], "# Continuation Note\n\nthree").id
        notes.add_note(db, task["id"], "unrelated", Author.USER)

    assert read(client, first)["superseded"]["note_id"] == second
    assert read(client, second)["superseded"]["note_id"] == third
    assert read(client, second)["superseded"]["marked_by"] == "cdeck"
    assert read(client, third)["superseded"] is None
    assert read(client, plain["id"])["superseded"] is None
    # The user may mark them like any other, but not give them another Category.
    refused(mark(client, third, category="plain"), "note_category_cdeck_only")


def test_a_refused_mark_does_not_change_the_category_either(client: TestClient, task: dict) -> None:
    its, newer = note(client, task["id"], agent=True), note(client, task["id"], agent=True)
    mark(client, its["id"], superseded_by_note_id=newer["id"])

    response = mark(client, its["id"], category="report", current=True, agent=True)

    refused(response, "agent_forbidden", 403)
    assert read(client, its["id"])["category"] is None
