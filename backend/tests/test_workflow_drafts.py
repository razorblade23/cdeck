"""Submitting a Workflow Draft over the web API (ADR-0060)."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import event
from sqlmodel import Session, select
from test_start_concurrency import Meanwhile
from workflow_helpers import MINIMAL, write_workflow

from cdeck.workflows import files
from cdeck.workflows.drafts import WorkflowDraft

pytestmark = pytest.mark.usefixtures("web_project")

AGENT = {"X-Cdeck-Author": "agent"}


def text_of(projects: str = "web") -> str:
    return MINIMAL.format(name="Mine", projects=projects)


def agent_for(client: TestClient) -> tuple[dict[str, str], int]:
    """The headers of an Agent working on a new Task of `web`, and the Task's number."""
    project = next(p for p in client.get("/api/projects").json() if p["name"] == "web")
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "T"}).json()
    return {**AGENT, "X-Cdeck-Session": str(task["id"])}, task["id"]


def submit(client: TestClient, file_id: str, text: str, headers=None, **body):
    return client.post(
        "/api/workflow-drafts",
        json={"id": file_id, "text": text, "reason": "Because.", **body},
        headers=headers or {},
    )


def stored(client: TestClient) -> list[WorkflowDraft]:
    with Session(client.app.state.engine) as db:
        return list(db.exec(select(WorkflowDraft)))


def version_of(client: TestClient, file_id: str) -> str:
    return client.get(f"/api/workflow-files/{file_id}").json()["version"]


def test_a_draft_of_a_new_file_is_stored_with_all_it_records(client: TestClient, workflows: Path):
    headers, task_id = agent_for(client)

    response = submit(client, "fresh", text_of(), headers)

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["file_id"], body["is_new"], body["text"], body["version"]) == (
        "fresh",
        True,
        text_of(),
        None,
    )
    assert (body["task_id"], body["reason"]) == (task_id, "Because.")
    [draft] = stored(client)
    assert (draft.file_id, draft.is_new, draft.text, draft.version) == (
        "fresh",
        True,
        text_of(),
        None,
    )
    assert (draft.task_id, draft.reason, draft.created_at is not None) == (
        task_id,
        "Because.",
        True,
    )


def test_a_draft_of_a_changed_file_keeps_the_version_it_was_written_against(
    client: TestClient, workflows: Path
):
    headers, _ = agent_for(client)
    write_workflow(workflows, "mine", text_of())
    version = version_of(client, "mine")

    response = submit(client, "mine", text_of().replace("Go?", "Ready?"), headers, version=version)

    assert response.status_code == 201, response.text
    assert response.json()["is_new"] is False
    [draft] = stored(client)
    assert (draft.is_new, draft.version) == (False, version)


def test_a_draft_is_never_a_file_or_a_workflow(client: TestClient, workflows: Path):
    headers, _ = agent_for(client)

    submit(client, "fresh", text_of(), headers)

    assert list(workflows.iterdir()) == []
    assert files.listed_paths() == {}
    assert client.get("/api/workflows").json() == []
    assert client.get("/api/workflow-files/fresh").status_code == 404


def test_a_text_that_fails_the_check_is_refused_with_the_error(client: TestClient, workflows: Path):
    headers, _ = agent_for(client)

    response = submit(client, "fresh", "version: 1\nprojects: [web]\nsteps: nope\n", headers)

    assert response.status_code == 422
    assert response.json()["reason"] == "invalid_workflow"
    assert response.json()["error"]
    assert stored(client) == []


def test_a_name_that_is_not_allowed_is_refused(client: TestClient, workflows: Path):
    response = submit(client, "Not Allowed", text_of())

    assert response.status_code == 422
    assert stored(client) == []


def test_a_new_draft_replaces_the_old_one_of_the_file(client: TestClient, workflows: Path):
    headers, _ = agent_for(client)
    submit(client, "fresh", text_of(), headers)
    submit(client, "other", text_of(), headers)

    again = submit(client, "fresh", text_of().replace("Go?", "Ready?"), headers, reason="Better.")

    assert again.status_code == 201
    by_file = {d.file_id: d for d in stored(client)}
    assert sorted(by_file) == ["fresh", "other"]
    assert "Ready?" in by_file["fresh"].text
    assert by_file["fresh"].reason == "Better."


def test_an_agent_may_change_a_file_that_names_its_project(client: TestClient, workflows: Path):
    headers, _ = agent_for(client)
    write_workflow(workflows, "both", text_of("web, other"))
    # `other` is no Project, so the file has an error, but it still names `web`.
    version = version_of(client, "both")

    response = submit(client, "both", text_of(), headers, version=version)

    assert response.status_code == 201, response.text


def test_an_agent_may_not_change_a_file_that_does_not_name_its_project(
    client: TestClient, workflows: Path, tmp_path: Path
):
    from test_projects import make_project

    other = tmp_path / "other"
    other.mkdir()
    make_project(client, other, "docs")
    headers, _ = agent_for(client)
    write_workflow(workflows, "theirs", text_of("docs"))
    version = version_of(client, "theirs")

    response = submit(client, "theirs", text_of("docs"), headers, version=version)

    assert response.status_code == 403
    assert response.json()["reason"] == "agent_forbidden"
    assert "web" in response.json()["message"] and "new file" in response.json()["message"]
    assert stored(client) == []

    # Nor may it take over the id of such a file by drafting it as new.
    assert submit(client, "theirs", text_of(), headers).status_code == 403
    # A person may draft a change to any file.
    assert submit(client, "theirs", text_of("docs"), version=version).status_code == 201


def test_a_new_file_may_name_other_projects_than_the_agents(
    client: TestClient, workflows: Path, tmp_path: Path
):
    from test_projects import make_project

    other = tmp_path / "other"
    other.mkdir()
    make_project(client, other, "docs")
    headers, _ = agent_for(client)

    assert submit(client, "fresh", text_of("docs"), headers).status_code == 201


def test_an_agent_outside_a_session_is_refused(client: TestClient, workflows: Path):
    response = submit(client, "fresh", text_of(), AGENT)

    assert response.status_code == 403
    assert stored(client) == []


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("projects: []\n", "projects: [web]\n"),
        ("projects:\n", "projects: [web]\n"),
        ("projects: [ ]  # none yet\n", "projects: [web]  # none yet\n"),
        ("", None),
    ],
)
def test_a_new_file_with_empty_projects_gets_the_agents_project(
    client: TestClient, workflows: Path, written: str, expected: str | None
):
    headers, _ = agent_for(client)
    rest = "steps:\n  - id: done\n    type: notify\n    message: Hi\n"

    response = submit(client, "fresh", f"version: 1\n{written}{rest}", headers)

    assert response.status_code == 201, response.text
    saved = response.json()["text"]
    if expected is None:  # no `projects:` at all: one is put at the top
        assert saved == f"projects: [web]\nversion: 1\n{rest}"
    else:
        assert saved == f"version: 1\n{expected}{rest}"


def test_a_draft_that_names_no_project_for_a_change_is_refused_as_invalid(
    client: TestClient, workflows: Path
):
    headers, _ = agent_for(client)
    write_workflow(workflows, "mine", text_of())
    version = version_of(client, "mine")
    text = "version: 1\nprojects: []\nsteps:\n  - id: x\n    type: notify\n    message: Hi\n"

    response = submit(client, "mine", text, headers, version=version)

    assert response.status_code == 422
    assert response.json()["reason"] == "invalid_workflow"


def test_a_new_file_whose_id_has_a_file_is_refused(client: TestClient, workflows: Path):
    headers, _ = agent_for(client)
    write_workflow(workflows, "mine", text_of())

    response = submit(client, "mine", text_of(), headers)

    assert response.status_code == 409
    assert response.json()["reason"] == "name_taken"


def test_a_changed_file_that_is_not_there_is_not_found(client: TestClient, workflows: Path):
    headers, _ = agent_for(client)

    response = submit(client, "absent", text_of(), headers, version="abc")

    assert response.status_code == 404
    assert response.json()["reason"] == "no_workflow_file"


def test_a_draft_is_not_offered_for_dispatch(client: TestClient, workflows: Path):
    headers, task_id = agent_for(client)
    submit(client, "fresh", text_of(), headers)

    assert client.get(f"/api/tasks/{task_id}/workflows").json() == []


def test_deleting_a_task_deletes_its_drafts_and_no_others(client: TestClient, workflows: Path):
    mine, task_id = agent_for(client)
    theirs, other_id = agent_for(client)
    submit(client, "mine", text_of(), mine)
    submit(client, "theirs", text_of(), theirs)
    submit(client, "yours", text_of())  # by a person, so no Task's

    assert client.delete(f"/api/tasks/{task_id}").status_code == 204

    assert sorted(d.file_id for d in stored(client)) == ["theirs", "yours"]
    assert other_id != task_id


def test_drafts_are_listed_with_what_they_record_newest_first(client: TestClient, workflows: Path):
    headers, task_id = agent_for(client)
    write_workflow(workflows, "old", MINIMAL.format(name="Old", projects="web"))
    submit(client, "fresh", text_of(), headers)
    submit(client, "old", text_of(), version=version_of(client, "old"))

    response = client.get("/api/workflow-drafts")

    assert response.status_code == 200
    items = response.json()
    assert [i["file_id"] for i in items] == ["old", "fresh"]
    assert [i["is_new"] for i in items] == [False, True]
    assert [i["task_id"] for i in items] == [None, task_id]
    assert items[1]["reason"] == "Because."
    assert items[1]["created_at"]
    assert client.get("/api/workflow-drafts", headers=headers).status_code == 200


def test_no_drafts_is_an_empty_list(client: TestClient):
    assert client.get("/api/workflow-drafts").json() == []


def test_one_draft_is_read_whole_and_an_unknown_one_is_not_found(
    client: TestClient, workflows: Path
):
    submit(client, "fresh", text_of())

    body = client.get("/api/workflow-drafts/fresh").json()
    missing = client.get("/api/workflow-drafts/nothing")

    assert (body["file_id"], body["text"], body["reason"]) == ("fresh", text_of(), "Because.")
    assert missing.status_code == 404
    assert missing.json()["reason"] == "no_workflow_draft"


def test_a_draft_is_discarded_by_a_person(client: TestClient, workflows: Path):
    submit(client, "fresh", text_of())

    assert client.delete("/api/workflow-drafts/fresh").status_code == 204

    assert stored(client) == []
    assert client.get("/api/workflow-drafts/fresh").status_code == 404
    assert client.delete("/api/workflow-drafts/fresh").status_code == 404


def test_an_agent_may_not_discard_a_draft(client: TestClient, workflows: Path):
    headers, _ = agent_for(client)
    submit(client, "fresh", text_of(), headers)

    response = client.delete("/api/workflow-drafts/fresh", headers=headers)

    assert response.status_code == 403
    assert response.json()["reason"] == "agent_forbidden"
    assert response.json()["message"].startswith("An Agent may not ")
    assert len(stored(client)) == 1


def test_a_draft_is_in_no_tasks_card_or_task_endpoint(client: TestClient, workflows: Path):
    headers, task_id = agent_for(client)
    submit(client, "fresh-draft-marker", text_of(), headers)

    for url in (f"/api/tasks/{task_id}", "/api/tasks"):
        assert "fresh-draft-marker" not in client.get(url).text
    project = next(p for p in client.get("/api/projects").json() if p["name"] == "web")
    assert "fresh-draft-marker" not in client.get(f"/api/projects/{project['id']}/tasks").text


def test_saving_a_changed_files_draft_and_then_discarding_it(client: TestClient, workflows: Path):
    write_workflow(workflows, "triage", text_of())
    changed = text_of().replace("Mine", "Changed")
    submit(client, "triage", changed, version=version_of(client, "triage"))

    saved = client.put(
        "/api/workflow-files/triage",
        json={"text": changed, "version": version_of(client, "triage")},
    )

    assert saved.status_code == 200, saved.text
    assert saved.json()["text"] == changed
    assert len(stored(client)) == 1  # the save itself keeps it, for the editor to discard
    assert client.delete("/api/workflow-drafts/triage").status_code == 204
    assert stored(client) == []


def test_a_refused_save_leaves_the_draft(client: TestClient, workflows: Path):
    write_workflow(workflows, "triage", text_of())
    submit(
        client, "triage", text_of().replace("Mine", "Changed"), version=version_of(client, "triage")
    )

    refused = client.put(
        "/api/workflow-files/triage", json={"text": "version: 1\nsteps: [", "version": "stale"}
    )

    assert refused.status_code >= 400
    assert len(stored(client)) == 1


def test_saving_a_new_files_draft_as_a_new_file_and_then_discarding_it(
    client: TestClient, workflows: Path
):
    submit(client, "fresh", text_of())

    saved = client.post("/api/workflow-files", json={"id": "fresh", "text": text_of()})

    assert saved.status_code == 201, saved.text
    assert saved.json()["text"] == text_of()
    assert (workflows / "fresh.yaml").read_text() == text_of()
    assert len(stored(client)) == 1
    assert client.delete("/api/workflow-drafts/fresh").status_code == 204
    assert stored(client) == []


def test_a_new_file_from_text_is_refused_where_invalid_or_widening(
    client: TestClient, workflows: Path
):
    invalid = client.post("/api/workflow-files", json={"id": "bad", "text": "version: 1\nsteps: ["})
    assert invalid.status_code == 422
    assert invalid.json()["reason"] == "invalid_workflow"
    assert not (workflows / "bad.yaml").exists()

    widening = (
        "version: 1\nprojects: [web]\ntrigger: {label: ready}\n"
        "steps:\n  - {id: build, type: agent}\n"
    )
    refused = client.post("/api/workflow-files", json={"id": "wide", "text": widening})
    assert refused.status_code == 409
    assert refused.json()["reason"] == "unconfirmed_widening"
    assert not (workflows / "wide.yaml").exists()
    confirmed = client.post(
        "/api/workflow-files", json={"id": "wide", "text": widening, "confirm_widening": True}
    )
    assert confirmed.status_code == 201, confirmed.text


def test_an_agent_sees_only_the_drafts_naming_its_project(
    client: TestClient, workflows: Path, tmp_path: Path
):
    from test_projects import make_project

    other = tmp_path / "other"
    other.mkdir()
    make_project(client, other, "docs")
    headers, _ = agent_for(client)
    write_workflow(workflows, "mine", text_of("web"))
    write_workflow(workflows, "theirs", text_of("docs"))
    submit(client, "mine", text_of("web"), version=version_of(client, "mine"))
    submit(client, "theirs", text_of("docs"), version=version_of(client, "theirs"))
    submit(client, "fresh-web", text_of("web"))
    submit(client, "fresh-docs", text_of("docs"))

    listed = client.get("/api/workflow-drafts", headers=headers).json()
    assert sorted(d["file_id"] for d in listed) == ["fresh-web", "mine"]
    for seen in ("mine", "fresh-web"):
        assert client.get(f"/api/workflow-drafts/{seen}", headers=headers).status_code == 200
        assert (
            client.get(f"/api/workflow-drafts/{seen}/summary", headers=headers).status_code == 200
        )
    for hidden in ("theirs", "fresh-docs"):
        for tail in ("", "/summary"):
            got = client.get(f"/api/workflow-drafts/{hidden}{tail}", headers=headers)
            unknown = client.get(f"/api/workflow-drafts/absent{tail}", headers=headers)
            assert got.status_code == 404
            assert got.json()["reason"] == "no_workflow_draft"
            assert got.text.replace(hidden, "absent") == unknown.text

    # A person sees all of them; so does an Agent outside a Session.
    assert len(client.get("/api/workflow-drafts").json()) == 4
    assert len(client.get("/api/workflow-drafts", headers=AGENT).json()) == 4
    assert client.get("/api/workflow-drafts/theirs", headers=AGENT).status_code == 200


def test_a_discard_that_names_a_replaced_draft_keeps_the_newer_one(
    client: TestClient, workflows: Path
):
    submit(client, "fresh", text_of())
    opened = client.get("/api/workflow-drafts/fresh").json()["created_at"]
    submit(client, "fresh", text_of(), reason="Again.")

    response = client.request("DELETE", "/api/workflow-drafts/fresh", params={"submitted": opened})

    assert response.status_code == 409
    assert response.json()["reason"] == "draft_replaced"
    assert [d.reason for d in stored(client)] == ["Again."]


def test_a_discard_that_names_the_draft_as_listed_discards_it(client: TestClient, workflows: Path):
    submit(client, "fresh", text_of())
    opened = client.get("/api/workflow-drafts/fresh").json()["created_at"]

    response = client.request("DELETE", "/api/workflow-drafts/fresh", params={"submitted": opened})

    assert response.status_code == 204
    assert stored(client) == []


def during(client: TestClient, statement_start: str, request: Callable[[], Response]) -> Meanwhile:
    """Have `request` start just after the next statement beginning like this has run."""
    meanwhile = Meanwhile(request, held_back=True)
    pending = [meanwhile]

    def after_statement(conn, cursor, statement: str, *args) -> None:
        if pending and statement.startswith(statement_start):
            pending.pop()()

    event.listen(client.app.state.engine, "after_cursor_execute", after_statement)
    return meanwhile


def discard(client: TestClient, file_id: str, submitted: str) -> Response:
    return client.request(
        "DELETE", f"/api/workflow-drafts/{file_id}", params={"submitted": submitted}
    )


def shown(client: TestClient, file_id: str) -> str:
    return client.get(f"/api/workflow-drafts/{file_id}").json()["created_at"]


def test_a_draft_that_arrives_during_a_discard_is_kept(client: TestClient, workflows: Path):
    submit(client, "fresh", text_of())
    opened = shown(client, "fresh")
    other = during(
        client, "SELECT workflowdraft.", lambda: submit(client, "fresh", text_of(), reason="Again.")
    )

    response = discard(client, "fresh", opened)

    assert other.response().status_code == 201
    assert [d.reason for d in stored(client)] == ["Again."]
    assert response.status_code == 204, response.text
    assert other.got_through is False


def test_a_discard_that_arrives_during_a_replacement_keeps_the_newer_draft(
    client: TestClient, workflows: Path
):
    submit(client, "fresh", text_of())
    opened = shown(client, "fresh")
    other = during(client, "INSERT INTO workflowdraft ", lambda: discard(client, "fresh", opened))

    assert submit(client, "fresh", text_of(), reason="Again.").status_code == 201

    refused = other.response()
    assert [d.reason for d in stored(client)] == ["Again."]
    assert (refused.status_code, refused.json()["reason"]) == (409, "draft_replaced")
    assert other.got_through is False


def test_a_replacement_with_an_earlier_time_is_kept(client: TestClient, workflows: Path):
    submit(client, "fresh", text_of())
    opened = shown(client, "fresh")
    submit(client, "fresh", text_of(), reason="Again.")
    # As where the machine's clock was set back between the two.
    with Session(client.app.state.engine) as db:
        [newer] = db.exec(select(WorkflowDraft))
        newer.created_at -= timedelta(hours=1)
        db.add(newer)
        db.commit()

    response = discard(client, "fresh", opened)

    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "draft_replaced"
    assert [d.reason for d in stored(client)] == ["Again."]


def test_discarding_a_draft_leaves_the_file_as_it_is(client: TestClient, workflows: Path):
    write_workflow(workflows, "mine", text_of())
    path = files.listed_paths()["mine"]
    before = path.read_bytes()
    changed = text_of().replace("Mine", "Changed")
    submit(client, "mine", changed, version=version_of(client, "mine"))

    assert discard(client, "mine", shown(client, "mine")).status_code == 204

    assert stored(client) == []
    assert path.read_bytes() == before


def test_a_version_2_draft_is_accepted(client: TestClient, workflows: Path):
    headers, _ = agent_for(client)

    response = submit(client, "fresh", text_of().replace("version: 1", "version: 2"), headers)

    assert response.status_code == 201, response.text
