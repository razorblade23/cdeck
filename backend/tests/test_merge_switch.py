"""The Project's switch Let Runs merge without you (ADR-0042), and what the Dispatch sheet says
of a Run that may merge: through the HTTP API.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_agent_rules import AGENT
from test_dispatch_sheet import sheet
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

pytestmark = pytest.mark.usefixtures("tracks_may_merge")

REPOSITORY = "razorblade23/cdeck"
MERGING = """\
version: 1
projects: [alpha]
steps:
  - {id: build, type: agent, prompt: Build.}
  - {id: merge, type: merge}
"""
NOT_MERGING = """\
version: 1
projects: [alpha]
steps:
  - {id: build, type: agent, prompt: Build.}
"""


def patch(client: TestClient, project: dict, headers: dict | None = None, **fields):
    return client.patch(f"/api/projects/{project['id']}", json=fields, headers=headers or {})


def test_a_new_project_does_not_let_runs_merge_without_you(
    client: TestClient, tmp_path: Path
) -> None:
    assert make_project(client, tmp_path)["merge_without_you"] is False


def test_the_switch_is_turned_on_and_off_and_read_back(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)

    on = patch(client, project, merge_without_you=True)

    assert on.status_code == 200, on.text
    assert on.json()["merge_without_you"] is True
    assert client.get("/api/projects").json()[0]["merge_without_you"] is True
    assert patch(client, project, name="renamed").json()["merge_without_you"] is True
    assert patch(client, project, merge_without_you=False).json()["merge_without_you"] is False


def test_the_switch_is_refused_for_a_project_without_a_github_repo(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    response = patch(client, project, merge_without_you=True)

    assert response.status_code == 422
    assert response.json()["reason"] == "project_without_repo"
    assert "no GitHub repo" in response.json()["message"]
    assert patch(client, project).json()["merge_without_you"] is False


def test_clearing_the_repo_leaves_the_saved_switch_and_it_can_still_be_turned_off(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)
    patch(client, project, merge_without_you=True)

    cleared = patch(client, project, github_repo=None)

    assert cleared.json()["merge_without_you"] is True
    assert patch(client, project, merge_without_you=False).status_code == 200


def test_an_agent_may_not_turn_the_switch_on(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)

    response = patch(client, project, AGENT, merge_without_you=True)

    assert response.status_code == 403
    assert response.json()["reason"] == "agent_forbidden"
    assert patch(client, project).json()["merge_without_you"] is False


@pytest.mark.parametrize(
    ("text", "switch", "repo", "says"),
    [
        (MERGING, True, True, True),
        (MERGING, False, True, False),
        (NOT_MERGING, True, True, False),
        (MERGING, True, False, False),
    ],
)
def test_the_dispatch_sheet_says_when_the_run_may_merge_without_you(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    text: str,
    switch: bool,
    repo: bool,
    says: bool,
) -> None:
    project = make_project(client, tmp_path, "alpha", github_repo=REPOSITORY)
    if switch:
        patch(client, project, merge_without_you=True)
    if not repo:
        patch(client, project, github_repo=None)
    write_workflow(workflows, "flow", text)
    task = make_task(client, project["id"], "work")

    found = sheet(client, task["id"], "flow")

    assert found.status_code == 200, found.text
    assert found.json()["merges_without_you"] is says
    assert [s["type"] for s in found.json()["steps"]] == [
        "agent",
        *(["merge"] if text == MERGING else []),
    ]


# --- Wait for checks (ADR-0042) ---------------------------------------------------------------


def test_wait_for_checks_is_on_for_a_new_project_and_can_be_turned_off_and_on(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)
    assert project["wait_for_checks"] is True

    assert patch(client, project, wait_for_checks=False).json()["wait_for_checks"] is False
    assert client.get("/api/projects").json()[0]["wait_for_checks"] is False
    assert patch(client, project, wait_for_checks=True).json()["wait_for_checks"] is True


def test_wait_for_checks_is_refused_for_a_project_without_a_github_repo(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    response = patch(client, project, wait_for_checks=False)

    assert response.status_code == 422
    assert response.json()["reason"] == "project_without_repo"
    assert patch(client, project).json()["wait_for_checks"] is True


def test_an_agent_may_not_change_wait_for_checks(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, github_repo=REPOSITORY)

    response = patch(client, project, AGENT, wait_for_checks=False)

    assert response.status_code == 403
    assert response.json()["reason"] == "agent_forbidden"
    assert patch(client, project).json()["wait_for_checks"] is True
