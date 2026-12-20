"""The summary of a Workflow Draft against the file as it is now (ADR-0060)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from workflow_helpers import write_workflow

pytestmark = pytest.mark.usefixtures("web_project")


def file_text(projects: str, steps: str) -> str:
    return f"version: 1\nname: Mine\nprojects: [{projects}]\nsteps:\n{steps}"


GATE = "  - id: {id}\n    type: gate\n    message: {message}\n    answers: [go, no]\n"
ISSUE = "  - id: {id}\n    type: issue\n    comment: {comment}\n"


def gate(id: str, message: str = "Go?") -> str:
    return GATE.format(id=id, message=message)


def draft(client: TestClient, file_id: str, text: str, version: str | None = None) -> None:
    response = client.post(
        "/api/workflow-drafts",
        json={"id": file_id, "text": text, "version": version, "reason": "Because."},
    )
    assert response.status_code == 201, response.text


def summary(client: TestClient, file_id: str):
    return client.get(f"/api/workflow-drafts/{file_id}/summary")


def test_for_a_new_file_every_step_is_added(client: TestClient, workflows: Path):
    steps = gate("ask") + ISSUE.format(id="say", comment="Hi")
    draft(client, "fresh", file_text("web", steps))

    response = summary(client, "fresh")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "steps_added": ["ask", "say"],
        "steps_removed": [],
        "steps_changed": [],
        "projects_added": ["web"],
        "projects_removed": [],
        "widens": [],
        "stale": False,
    }


def test_steps_are_added_removed_and_changed_by_id(client: TestClient, workflows: Path):
    before = gate("keep") + gate("edit") + gate("drop")
    write_workflow(workflows, "mine", file_text("web", before))
    version = client.get("/api/workflow-files/mine").json()["version"]
    after = gate("keep") + gate("edit", "Really?") + gate("new")
    draft(client, "mine", file_text("web", after), version)

    body = summary(client, "mine").json()

    assert body["steps_added"] == ["new"]
    assert body["steps_removed"] == ["drop"]
    assert body["steps_changed"] == ["edit"]


def test_a_draft_that_changes_nothing_has_an_empty_summary(client: TestClient, workflows: Path):
    text = file_text("web", gate("ask"))
    write_workflow(workflows, "mine", text)
    draft(client, "mine", text, client.get("/api/workflow-files/mine").json()["version"])

    assert summary(client, "mine").json() == {
        "steps_added": [],
        "steps_removed": [],
        "steps_changed": [],
        "projects_added": [],
        "projects_removed": [],
        "widens": [],
        "stale": False,
    }


def test_projects_added_and_removed_are_listed(client: TestClient, workflows: Path, tmp_path: Path):
    from test_projects import make_project

    (tmp_path / "docs").mkdir()
    make_project(client, tmp_path / "docs", "docs")
    # `old` is no Project, so the file has an error, but the summary still reads it.
    write_workflow(workflows, "mine", file_text("web, old", gate("ask")))
    version = client.get("/api/workflow-files/mine").json()["version"]
    draft(client, "mine", file_text("web, docs", gate("ask")), version)

    body = summary(client, "mine").json()

    assert (body["projects_added"], body["projects_removed"]) == (["docs"], ["old"])


def test_steps_inside_a_condition_are_found(client: TestClient, workflows: Path):
    text = (
        "version: 1\nname: Mine\nprojects: [web]\nsteps:\n"
        + gate("ask")
        + "  - id: branch\n    type: condition\n    value: ask.answer\n    cases:\n"
        + "      go:\n"
        + "        - id: inner\n          type: gate\n          message: Deep?\n"
        + "          answers: [go, no]\n"
        + "    otherwise: []\n"
    )
    write_workflow(workflows, "mine", text)
    version = client.get("/api/workflow-files/mine").json()["version"]
    draft(client, "mine", text.replace("Deep?", "Deeper?"), version)

    assert summary(client, "mine").json()["steps_changed"] == ["inner"]


def test_a_draft_that_is_not_there_is_refused(client: TestClient, workflows: Path):
    response = summary(client, "nothing")

    assert response.status_code == 404
    assert response.json()["reason"] == "no_workflow_draft"


AGENT = "  - {id: build, type: agent}\n"


def widening_text(extra: str = "") -> str:
    return "version: 1\nprojects: [web]\n" + extra + "steps:\n" + AGENT


def version_of(client: TestClient, file_id: str) -> str:
    return client.get(f"/api/workflow-files/{file_id}").json()["version"]


def test_widens_lists_what_the_save_would_ask_to_confirm(client: TestClient, workflows: Path):
    write_workflow(workflows, "mine", widening_text())
    after = widening_text("trigger: {label: ready}\ngrants: {net: {domains: [a.example]}}\n")
    draft(client, "mine", after, version_of(client, "mine"))

    body = summary(client, "mine").json()

    assert body["widens"] == [
        "Grant 'net' is added: domain 'a.example'.",
        "A Trigger is added for the label 'ready'.",
    ]


def test_a_new_file_widens_with_everything_it_has(client: TestClient, workflows: Path):
    draft(client, "fresh", widening_text("trigger: {label: ready}\n"))

    assert summary(client, "fresh").json()["widens"] == [
        "A Trigger is added for the label 'ready'."
    ]


def test_a_draft_that_narrows_widens_nothing(client: TestClient, workflows: Path):
    write_workflow(workflows, "mine", widening_text("trigger: {label: ready}\n"))
    draft(client, "mine", widening_text(), version_of(client, "mine"))

    assert summary(client, "mine").json()["widens"] == []


def test_a_draft_is_not_stale_while_the_version_matches(client: TestClient, workflows: Path):
    write_workflow(workflows, "mine", widening_text())
    draft(client, "mine", widening_text(), version_of(client, "mine"))

    assert summary(client, "mine").json()["stale"] is False


def test_a_draft_is_stale_once_the_file_has_changed(client: TestClient, workflows: Path):
    write_workflow(workflows, "mine", widening_text())
    draft(client, "mine", widening_text(), version_of(client, "mine"))
    write_workflow(workflows, "mine", widening_text("trigger: {label: ready}\n"))

    assert summary(client, "mine").json()["stale"] is True


def test_a_draft_of_a_file_since_deleted_is_stale(client: TestClient, workflows: Path):
    write_workflow(workflows, "mine", widening_text())
    draft(client, "mine", widening_text(), version_of(client, "mine"))
    (workflows / "mine.yaml").unlink()

    assert summary(client, "mine").json()["stale"] is True


def test_a_new_file_draft_is_stale_once_its_id_is_taken(client: TestClient, workflows: Path):
    draft(client, "fresh", widening_text())
    assert summary(client, "fresh").json()["stale"] is False
    write_workflow(workflows, "fresh", widening_text())

    assert summary(client, "fresh").json()["stale"] is True
