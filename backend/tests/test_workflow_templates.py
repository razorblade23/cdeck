"""Starting a new Workflow file from a template over the web API (ADR-0022)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_projects import make_project
from test_workflow_files import files_in, listing, read, refused

from cdeck.workflows import editing, starting_points

REFERENCE = Path(__file__).parents[2] / "docs" / "workflows" / "triage.yaml"


pytestmark = pytest.mark.usefixtures("web_project")


def from_template(client: TestClient, file_id: str, projects: list[str], **flags: bool):
    body = {"id": file_id, "projects": projects, "template": "triage", **flags}
    return client.post("/api/workflow-files", json=body)


def test_an_unconfirmed_create_lists_the_grants_and_writes_nothing(
    client: TestClient, workflows: Path
):
    body = {"id": "mine", "projects": ["web"], "template": "small"}

    refusal = refused(client.post("/api/workflow-files", json=body), 409, "unconfirmed_widening")

    assert "Grant 'python' is added" in " ".join(refusal["changes"])
    assert files_in(workflows) == []


def test_triage_grants_nothing_so_it_is_created_without_confirming(
    client: TestClient, workflows: Path
):
    assert from_template(client, "mine", ["web"]).status_code == 201
    assert files_in(workflows) == ["mine.yaml"]


def test_a_confirmed_create_writes_the_reference_workflow_for_the_projects_chosen(
    client: TestClient, tmp_path: Path, workflows: Path
):
    make_project(client, tmp_path, "api: old")

    response = from_template(client, "mine", ["web", "api: old"])

    assert response.status_code == 201, response.text
    assert response.json() == read(client, "mine")
    assert response.json()["file_name"] == "mine.yaml"
    assert listing(client) == {"mine": None}
    assert (workflows / "mine.yaml").read_text() == REFERENCE.read_text().replace(
        "\nprojects: [cdeck]\n", "\nprojects: [web, 'api: old']\n"
    )


def test_the_template_shipped_is_the_documented_reference():
    shipped = Path(editing.__file__).parent / "templates" / "triage.yaml"

    assert shipped.read_bytes() == REFERENCE.read_bytes()


@pytest.mark.parametrize("projects", [[], ["nowhere"]])
def test_projects_that_will_not_do_are_refused_before_confirming(
    client: TestClient, workflows: Path, projects: list[str]
):
    refused(from_template(client, "mine", projects), 422, "invalid_workflow")

    assert files_in(workflows) == []


@pytest.mark.parametrize("confirmed", [False, True])
def test_a_name_is_refused_as_for_any_create(client: TestClient, workflows: Path, confirmed: bool):
    (workflows / "taken.yml").write_text("mine\n")

    bad = from_template(client, "../x", ["web"], confirm_widening=confirmed)
    taken = from_template(client, "taken", ["web"], confirm_widening=confirmed)

    refused(bad, 422, "unusable_name")
    refused(taken, 409, "name_taken")
    assert files_in(workflows) == ["taken.yml"]
    assert (workflows / "taken.yml").read_text() == "mine\n"


def test_a_template_that_there_is_not_is_refused(client: TestClient, workflows: Path):
    body = {"id": "mine", "projects": ["web"], "template": "../schema"}

    assert client.post("/api/workflow-files", json=body).status_code == 422
    assert files_in(workflows) == []


@pytest.mark.parametrize("starting_point", ["trivial", "small", "implement", "breakdown"])
def test_a_file_from_a_starting_point_suits_a_project_of_any_layout(
    client: TestClient, workflows: Path, tmp_path: Path, starting_point: str
):
    # The working directory of `web` has no `backend` or `frontend`.
    assert not (tmp_path / "backend").exists() and not (tmp_path / "frontend").exists()
    body = {"id": "mine", "projects": ["web"], "template": starting_point, "confirm_widening": True}

    response = client.post("/api/workflow-files", json=body)

    assert response.status_code == 201, response.text
    made = {"id": "mine", "text": (workflows / "mine.yaml").read_text()}
    checked = client.post("/api/workflow-check", json=made).json()
    assert (checked["error"], checked["warnings"]) == (None, [])


@pytest.mark.parametrize("starting_point", starting_points.IDS)
def test_every_starting_point_creates_a_file_for_the_projects_chosen(
    client: TestClient, workflows: Path, starting_point: str
):
    # triage-local is invalid until the Backend it names is set in Settings.
    backend = {
        "name": "local",
        "address": "http://localhost:11434",
        "model": "m",
        "context_size": 8192,
    }
    assert client.post("/api/backends", json=backend).status_code == 201
    body = {
        "id": "mine",
        "projects": ["web"],
        "template": starting_point,
        "confirm_widening": True,
    }

    response = client.post("/api/workflow-files", json=body)

    assert response.status_code == 201, response.text
    shipped = (starting_points.TEMPLATES / f"{starting_point}.yaml").read_text()
    assert (workflows / "mine.yaml").read_text() == shipped.replace(
        "\nprojects: [cdeck]\n", "\nprojects: [web]\n"
    )
