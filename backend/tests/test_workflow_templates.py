"""Starting a new Workflow file from a template over the web API (ADR-0022)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_projects import make_project
from test_workflow_files import files_in, listing, read, refused

from cdeck.workflows import editing

REFERENCE = Path(__file__).parents[2] / "docs" / "workflows" / "triage.yaml"


@pytest.fixture(autouse=True)
def projects(client: TestClient, tmp_path: Path) -> None:
    make_project(client, tmp_path, "web")


def from_template(client: TestClient, file_id: str, projects: list[str], **flags: bool):
    body = {"id": file_id, "projects": projects, "template": "triage", **flags}
    return client.post("/api/workflow-files", json=body)


def test_an_unconfirmed_create_lists_the_grants_and_writes_nothing(
    client: TestClient, workflows: Path
):
    body = refused(from_template(client, "mine", ["web"]), 409, "unconfirmed_widening")

    assert body["changes"] == [
        "Grant 'python' is added: domain 'pypi.org', domain 'files.pythonhosted.org', "
        "read path '~/.local/bin', read path '~/.local/share/uv/python'.",
        "Grant 'node' is added: domain 'registry.npmjs.org', "
        "read path '~/.nvm/versions/node/v24.11.0'.",
        "Grant 'tests' is added: Unix sockets, command timeout of 15 minutes.",
        "Agent step 'triage' now names the Grant 'python'.",
        "Agent step 'implement' now names the Grant 'python'.",
        "Agent step 'implement' now names the Grant 'node'.",
        "Agent step 'implement' now names the Grant 'tests'.",
    ]
    assert files_in(workflows) == []


def test_a_confirmed_create_writes_the_reference_workflow_for_the_projects_chosen(
    client: TestClient, tmp_path: Path, workflows: Path
):
    make_project(client, tmp_path, "api: old")

    response = from_template(client, "mine", ["web", "api: old"], confirm_widening=True)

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
