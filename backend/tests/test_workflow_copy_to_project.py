"""Copying a Workflow file to one Project: duplicate with a `project` (T-929)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_projects import make_project
from test_workflow_files import files_in, read, refused, text_of
from workflow_helpers import write_workflow

pytestmark = pytest.mark.usefixtures("web_project")

FILE = """\
# Above
version: 1
name: Flow  # its name
projects:{projects}
# Between
steps:
  - id: notify
    type: notify
    message: Done.  # [web, api]
"""
GIVES = "grants: {net: {domains: [example.com]}}\ntrigger: {label: x}\n"


@pytest.fixture(autouse=True)
def api_project(client: TestClient, tmp_path: Path, web_project) -> None:
    make_project(client, tmp_path, "api")


def copy_to(client: TestClient, project: str, new_id: str = "copy", **body):
    return client.post(
        "/api/workflow-files/flow/duplicate",
        json={"new_id": new_id, "project": project, **body},
    )


def copied(client: TestClient, workflows: Path, data: bytes, project: str = "api") -> bytes:
    """What the copy to `project` of a file holding `data` holds."""
    (workflows / "flow.yaml").write_bytes(data)
    response = copy_to(client, project)
    assert response.status_code == 201, response.text
    assert response.json() == read(client, "copy")
    assert response.json()["error"] is None
    assert (workflows / "flow.yaml").read_bytes() == data
    return (workflows / "copy.yaml").read_bytes()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (" [web, api]", " [api]"),
        (" ['web', \"api\"]  # both", " [api]  # both"),
        (" [\n    web,\n    api,\n  ]", " [api]"),
        ("\n  - web\n  - api", "\n  - api"),
        ("\n- 'web'\n- \"api\"  # last", "\n- api  # last"),
        ("\n  # first\n  - web  # one\n  # two\n  - api", "\n  # first\n  - api"),
    ],
)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_the_copy_names_only_the_project_with_all_else_as_written(
    client: TestClient, workflows: Path, before: str, after: str, newline: str
):
    def data(projects: str, name: str) -> bytes:
        text = FILE.format(projects=projects).replace("name: Flow", f"name: {name}")
        return text.replace("\n", newline).encode()

    assert copied(client, workflows, data(before, "Flow")) == data(after, "copy")


@pytest.mark.parametrize("name", ["yes: [it], is", "null", "123", "off", "a #b", "čaj"])
def test_the_project_is_written_so_that_it_is_read_back_as_text(
    client: TestClient, tmp_path: Path, workflows: Path, name: str
):
    make_project(client, tmp_path, name)
    (workflows / "flow.yaml").write_text(text_of(projects="web"), encoding="utf-8")

    response = copy_to(client, name)

    assert response.status_code == 201, response.text
    assert response.json()["error"] is None


def test_the_copy_keeps_the_extension_and_has_its_trigger_off(client: TestClient, workflows: Path):
    write_workflow(workflows, "flow", text_of(projects="web, api") + GIVES, extension=".yml")

    response = copy_to(client, "api")

    assert response.status_code == 201, response.text
    assert response.json()["file_name"] == "copy.yml"
    assert "trigger: {label: x, enabled: false}" in response.json()["text"]


@pytest.mark.parametrize(
    "text",
    [
        text_of(projects="web") + GIVES,  # doesn't name the Project
        text_of(projects="web, api") + GIVES + "nonsense: 1\n",  # not valid
    ],
)
def test_giving_grants_and_a_trigger_to_a_new_project_is_confirmed(
    client: TestClient, workflows: Path, text: str
):
    write_workflow(workflows, "flow", text)

    body = refused(copy_to(client, "api"), 409, "unconfirmed_widening")

    assert any("'net' is added" in change for change in body["changes"])
    assert any("Trigger is added" in change for change in body["changes"])
    assert files_in(workflows) == ["flow.yaml"]

    response = copy_to(client, "api", confirm_widening=True)

    assert response.status_code == 201, response.text
    assert response.json()["text"].count("projects: [api]") == 1
    assert (workflows / "flow.yaml").read_text() == text


def test_nothing_is_asked_where_the_copy_has_nothing_to_give(client: TestClient, workflows: Path):
    write_workflow(workflows, "flow", text_of(projects="web"))

    assert copy_to(client, "api").status_code == 201


@pytest.mark.parametrize(
    "text",
    [
        "x: &p [web]\nprojects: *p\n",
        "projects: &p [web, api]\n",
        "projects: &p\n  - web\n",
        "x: &n web\nprojects:\n  - *n\n",
        "x: &n web\nprojects: [api, *n]\n",
        "projects:\n  - &n web\nx: *n\n",
        "projects: [web,  # why\n  api]\n",
        "projects: web\n",
        "steps: []\n",
        "projects: [web\n",
        "- web\n",
    ],
)
def test_projects_that_cannot_be_changed_in_place_stop_the_copy(
    client: TestClient, workflows: Path, text: str
):
    write_workflow(workflows, "flow", text)

    body = refused(copy_to(client, "api", confirm_widening=True), 422, "projects_not_changed")

    assert "projects:" in body["message"]
    assert files_in(workflows) == ["flow.yaml"]


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("projects: [web\n", "can't be read as YAML: "),
        ("projects: [web,  # why\n  api]\n", "Move it out of the list"),
        ("projects: web\n", "as a list of names"),
    ],
)
def test_the_refusal_says_what_is_in_the_way(
    client: TestClient, workflows: Path, text: str, says: str
):
    write_workflow(workflows, "flow", text)

    body = refused(copy_to(client, "api"), 422, "projects_not_changed")

    assert says in body["message"]
    assert ("as a list of names" in body["message"]) == (says == "as a list of names")


def test_a_file_changed_since_it_was_read_is_not_copied(client: TestClient, workflows: Path):
    write_workflow(workflows, "flow", text_of(projects="web"))
    version = read(client, "flow")["version"]
    write_workflow(workflows, "flow", text_of(projects="web") + GIVES)

    refused(copy_to(client, "api", version=version, confirm_widening=True), 409, "file_changed")

    assert files_in(workflows) == ["flow.yaml"]

    response = copy_to(
        client, "api", version=read(client, "flow")["version"], confirm_widening=True
    )

    assert response.status_code == 201, response.text


def test_a_copy_not_valid_for_its_one_project_is_written_with_its_error(
    client: TestClient, workflows: Path
):
    for project in client.get("/api/projects").json():
        areas = [{"name": f"{project['name']}-area", "description": "x"}]
        response = client.patch(f"/api/projects/{project['id']}", json={"areas": areas})
        assert response.status_code == 200, response.text
    text = """\
version: 1
projects: [web, api]
steps:
  - id: triage
    type: agent
    changes_files: false
    assess: {when: {outcome: [ready]}, areas: areas, reason: why}
    output:
      type: object
      required: [outcome, areas, why]
      properties:
        outcome: {type: string, enum: [ready]}
        areas: {type: array, items: {type: string, enum: [web-area, api-area]}}
        why: {type: string}
"""
    write_workflow(workflows, "flow", text)
    assert read(client, "flow")["error"] is None

    response = copy_to(client, "api")

    assert response.status_code == 201, response.text
    assert "'web-area', which is not an Area" in response.json()["error"]
    assert (workflows / "copy.yaml").read_text() == text.replace("[web, api]", "[api]")


@pytest.mark.parametrize("project", ["nowhere", "", "API "])
def test_a_name_that_is_no_project_is_refused(client: TestClient, workflows: Path, project: str):
    write_workflow(workflows, "flow", text_of(projects="web"))

    refused(copy_to(client, project), 422, "unknown_project")

    assert files_in(workflows) == ["flow.yaml"]


def test_a_copy_to_a_taken_name_is_refused(client: TestClient, workflows: Path):
    write_workflow(workflows, "flow", text_of(projects="web"))

    refused(copy_to(client, "api", new_id="flow"), 409, "name_taken")

    assert files_in(workflows) == ["flow.yaml"]


def test_an_agent_may_not_copy_to_a_project(client: TestClient, workflows: Path):
    write_workflow(workflows, "flow", text_of(projects="web"))

    response = client.post(
        "/api/workflow-files/flow/duplicate",
        json={"new_id": "copy", "project": "api"},
        headers={"X-Cdeck-Author": "agent"},
    )

    refused(response, 403, "agent_forbidden")
    assert files_in(workflows) == ["flow.yaml"]
