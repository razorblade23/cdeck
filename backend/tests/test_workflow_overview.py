"""The Workflows tab's list: every Workflow file, whatever Project it names."""

from pathlib import Path

from fastapi.testclient import TestClient
from test_projects import make_project
from test_triggers import triggered
from workflow_helpers import minimal, write_workflow


def overview(client: TestClient) -> list[dict]:
    response = client.get("/api/workflows")
    assert response.status_code == 200, response.text
    return response.json()


def test_every_file_is_listed_whatever_project_it_names(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    make_project(client, tmp_path, "mine")
    make_project(client, tmp_path, "other")
    minimal(workflows, "b-review", "other", name="Review it")
    minimal(workflows, "a-both", "mine, other")

    assert overview(client) == [
        {
            "id": "a-both",
            "file_name": "a-both.yaml",
            "name": "a-both",
            "description": None,
            "projects": ["mine", "other"],
            "usable": True,
            "unusable_reason": None,
            "trigger_label": None,
            "trigger_state": None,
            "warnings": [],
        },
        {
            "id": "b-review",
            "file_name": "b-review.yaml",
            "name": "Review it",
            "description": None,
            "projects": ["other"],
            "usable": True,
            "unusable_reason": None,
            "trigger_label": None,
            "trigger_state": None,
            "warnings": [],
        },
    ]


def test_an_invalid_file_is_listed_with_its_error(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    make_project(client, tmp_path, "mine")
    write_workflow(workflows, "broken", "version: 1\nprojects: [nowhere]\nsteps: []\n")
    (workflows / "worse.yaml").write_text("just text")

    by_id = {w["id"]: w for w in overview(client)}

    assert by_id["broken"]["usable"] is False
    assert by_id["broken"]["unusable_reason"]
    assert by_id["broken"]["trigger_state"] is None
    assert by_id["worse"]["usable"] is False
    assert by_id["worse"]["projects"] is None
    assert by_id["worse"]["file_name"] == "worse.yaml"
    assert "mapping" in by_id["worse"]["unusable_reason"]


def test_triggers_are_live_disabled_or_clashing(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    make_project(client, tmp_path, "mine")
    triggered(workflows, "a-live", "solo")
    triggered(workflows, "b-off", "quiet", enabled=False)
    triggered(workflows, "c-one", "same")
    triggered(workflows, "d-two", "Same")
    minimal(workflows, "e-none", "mine")

    by_id = {w["id"]: w for w in overview(client)}

    assert (by_id["a-live"]["trigger_label"], by_id["a-live"]["trigger_state"]) == ("solo", "live")
    assert by_id["b-off"]["trigger_state"] == "disabled"
    assert by_id["c-one"]["trigger_state"] == "clashing"
    assert by_id["d-two"]["trigger_state"] == "clashing"
    assert by_id["e-none"]["trigger_label"] is None


def test_the_same_label_in_files_for_different_projects_does_not_clash(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    make_project(client, tmp_path, "mine")
    make_project(client, tmp_path, "other")
    for file_id, project in (("a", "mine"), ("b", "other")):
        write_workflow(
            workflows,
            file_id,
            "version: 1\nprojects: [{p}]\ntrigger: {{label: go}}\nsteps:\n"
            "  - {{id: ask, type: gate, message: Go, answers: [go]}}\n",
            p=project,
        )

    assert {w["trigger_state"] for w in overview(client)} == {"live"}


def test_no_directory_lists_nothing(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "nothing"))

    assert overview(client) == []
