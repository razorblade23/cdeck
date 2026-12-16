"""The Workflows a Task's `▷ Workflow` menu lists."""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import link
from run_helpers import dispatch
from test_projects import make_project
from test_sync import REPO
from test_tasks import make_task
from workflow_helpers import (
    CHANGES_FILES,
    MINIMAL,
    WITH_ISSUE_REFERENCE,
    WITH_ISSUE_STEP,
    listed,
    minimal,
    write_workflow,
)
from worktree_helpers import switched_on


def test_a_valid_file_is_listed_for_a_task_of_a_project_it_names_and_not_for_others(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    mine = make_project(client, tmp_path, "mine")
    other = make_project(client, tmp_path, "other")
    minimal(workflows, "review", "mine", name="Review it")
    mine_task = make_task(client, mine["id"])
    other_task = make_task(client, other["id"])

    assert listed(client, mine_task["id"]) == [
        {
            "id": "review",
            "name": "Review it",
            "description": None,
            "usable": True,
            "unusable_reason": None,
            "trigger_label": None,
            "trigger_state": None,
        }
    ]
    assert listed(client, other_task["id"]) == []


def test_a_file_without_a_name_is_shown_by_its_file_name(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "plain", WITH_ISSUE_STEP.replace("label", "x"), projects="mine")
    write_workflow(
        workflows,
        "gated",
        "version: 1\nprojects: [mine]\ndescription: Asks first.\nsteps:\n"
        "  - {id: ask, type: gate, message: Go, answers: [go]}\n",
    )
    task = make_task(client, project["id"])

    by_id = {w["id"]: w for w in listed(client, task["id"])}

    assert by_id["gated"]["name"] == "gated"
    assert by_id["gated"]["description"] == "Asks first."


def test_files_are_listed_in_order_of_name_and_other_files_are_ignored(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "b-second", "mine")
    minimal(workflows, "a-first", "mine")
    (workflows / "notes.txt").write_text("not a workflow")
    task = make_task(client, project["id"])

    assert [w["id"] for w in listed(client, task["id"])] == ["a-first", "b-second"]


def test_no_directory_of_workflow_files_lists_nothing(
    client: TestClient, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "nowhere"))
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"])

    assert listed(client, task["id"]) == []


def test_files_are_read_again_at_every_listing(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    path = minimal(workflows, "flow", "mine", name="Old")
    assert listed(client, task["id"])[0]["name"] == "Old"

    minimal(workflows, "flow", "mine", name="New")
    assert listed(client, task["id"])[0]["name"] == "New"

    path.unlink()
    assert listed(client, task["id"]) == []


def test_an_invalid_file_is_listed_with_its_error_and_never_falls_back_to_an_older_version(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    minimal(workflows, "flow", "mine", name="Good")
    assert listed(client, task["id"])[0]["usable"] is True

    write_workflow(workflows, "flow", "version: 1\nprojects: [mine]\nsteps: oops\n")
    [entry] = listed(client, task["id"])

    assert entry["id"] == "flow"
    assert entry["name"] == "flow"
    assert entry["usable"] is False
    assert "steps" in entry["unusable_reason"]


def test_a_file_that_is_not_yaml_is_listed_as_unusable_for_every_project(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    (workflows / "broken.yaml").write_text("projects: [mine\n  steps: -")

    [entry] = listed(client, task["id"])

    assert entry["id"] == "broken"
    assert entry["usable"] is False
    assert entry["unusable_reason"]


def test_a_file_naming_an_unknown_project_is_unusable_where_it_names_a_known_one(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    minimal(workflows, "flow", "mine, ghost")

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert "ghost" in entry["unusable_reason"]


def test_a_file_with_an_issue_step_is_disabled_on_a_local_task_and_an_issue_reference_is_not(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    task = make_task(client, project["id"])
    write_workflow(workflows, "writes", WITH_ISSUE_STEP, projects="mine")
    write_workflow(workflows, "reads", WITH_ISSUE_REFERENCE, projects="mine")
    minimal(workflows, "plain", "mine")

    by_id = {w["id"]: w for w in listed(client, task["id"])}

    for file_id in ("plain", "reads"):  # `{{ issue }}` is the Task's text
        assert by_id[file_id]["usable"] is True
    assert by_id["writes"]["usable"] is False
    assert "Local" in by_id["writes"]["unusable_reason"]

    github.open_issue(REPO, 7, "A bug")
    assert link(client, task["id"], 7).status_code == 200
    assert all(w["usable"] for w in listed(client, task["id"]))


def test_a_file_changing_step_is_disabled_where_parallel_sessions_are_off(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path
) -> None:
    off = make_project(client, tmp_path, "off")
    on = switched_on(client, git, tmp_path)
    write_workflow(workflows, "build", CHANGES_FILES, projects=f"off, {on['name']}")
    off_task = make_task(client, off["id"])
    on_task = make_task(client, on["id"])

    [entry] = listed(client, off_task["id"])
    assert entry["usable"] is False
    assert "Parallel Sessions" in entry["unusable_reason"]
    assert listed(client, on_task["id"])[0]["usable"] is True


def test_an_unknown_task_is_404(client: TestClient, workflows: Path) -> None:
    assert client.get("/api/tasks/999/workflows").status_code == 404


def test_the_json_schema_is_published(client: TestClient) -> None:
    response = client.get("/api/workflow-schema")

    assert response.status_code == 200
    schema = response.json()
    assert schema["$schema"].startswith("https://json-schema.org/")
    assert schema["required"] == ["version", "projects", "steps"]


def test_a_file_named_yml_is_a_workflow_and_can_be_dispatched_from_its_sheet(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "x", MINIMAL, extension=".yml", name="Ex", projects="mine")
    task = make_task(client, project["id"])

    [entry] = listed(client, task["id"])
    sheet = client.get(f"/api/tasks/{task['id']}/workflows/x/sheet")

    assert (entry["id"], entry["name"], entry["usable"]) == ("x", "Ex", True)
    assert sheet.status_code == 200, sheet.text
    assert client.get(f"/api/tasks/{task['id']}/workflows/nope/sheet").status_code == 404


def test_an_invalid_yml_file_is_listed_as_unusable_with_its_reason(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(
        workflows, "flow", "version: 1\nprojects: [mine]\nsteps: oops\n", extension=".yml"
    )

    [entry] = listed(client, task["id"])

    assert entry["id"] == "flow"
    assert entry["usable"] is False
    assert "steps" in entry["unusable_reason"]


def test_where_both_extensions_exist_only_the_yaml_file_is_read_and_the_id_is_listed_once(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "x", MINIMAL, extension=".yml", name="From yml", projects="mine")
    write_workflow(workflows, "x", MINIMAL, extension=".yaml", name="From yaml", projects="mine")
    write_workflow(workflows, "a", MINIMAL, extension=".yml", name="A", projects="mine")

    entries = listed(client, task["id"])

    assert [(e["id"], e["name"]) for e in entries] == [("a", "A"), ("x", "From yaml")]


@pytest.mark.parametrize(
    ("file_id", "extension"),
    [
        ("my triage", ".yaml"),
        ("_x", ".yml"),
        ("a+b", ".yaml"),
        ("triage (v2)", ".yml"),
        ("čišćenje", ".yaml"),
    ],
)
def test_a_file_whose_name_cannot_identify_a_workflow_is_listed_unusable(
    client: TestClient, tmp_path: Path, workflows: Path, file_id: str, extension: str
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, file_id, MINIMAL, extension=extension, name="Shown", projects="mine")
    task = make_task(client, project["id"])

    [in_menu] = listed(client, task["id"])
    [in_overview] = client.get("/api/workflows").json()

    for entry in (in_menu, in_overview):
        assert entry["id"] == file_id
        assert entry["name"] == "Shown"
        assert entry["usable"] is False
        assert "Rename the file" in entry["unusable_reason"]
        assert "ASCII letters, digits, `.`, `_` and `-`" in entry["unusable_reason"]


def test_a_dot_underscore_or_hyphen_after_the_first_character_leaves_a_file_usable(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "2-triage_v1.2", "mine")
    task = make_task(client, project["id"])

    [entry] = listed(client, task["id"])

    assert entry["usable"] is True
    response = dispatch(client, task["id"], entry["id"])
    assert response.status_code == 201, response.text


@pytest.mark.parametrize("text", ["version: [", "just text"])
def test_a_badly_named_file_that_cannot_be_read_is_still_told_to_be_renamed(
    client: TestClient, workflows: Path, text: str
) -> None:
    (workflows / "my triage.yaml").write_text(text)

    [entry] = client.get("/api/workflows").json()

    assert "Rename the file" in entry["unusable_reason"]
