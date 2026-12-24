"""The warnings of Verify commands whose `dir` a Project of the file doesn't have."""

from pathlib import Path

import pytest
from cdeck_cli_runner import CdeckCli
from fake_git import FakeGit
from fastapi.testclient import TestClient
from run_helpers import dispatched
from test_projects import make_project
from workflow_helpers import listed, write_workflow
from worktree_helpers import updated

FILE = """version: 1
projects: [with, without]
steps:
  - {{id: ok, type: gate, message: Go, answers: [go]}}
  - id: implement
    type: agent
    prompt: Do it
    verify:
      commands:
        - {{run: "true", dir: {dir}}}
        - {{run: "false", dir: {dir}}}
        - {{run: "true"}}
"""

NESTED = """version: 2
projects: [without]
steps:
  - id: look
    type: agent
    prompt: Look
    changes_files: false
    output:
      type: object
      required: [kind]
      properties: {kind: {enum: [a, b]}}
  - id: pick
    type: condition
    value: look.kind
    cases:
      a:
          - id: inside
            type: agent
            prompt: Do it
            verify: {commands: [{run: "true", dir: one}]}
    otherwise:
      - id: again
        type: repeat
        max: 2
        until: {value: test.kind, in: [a]}
        steps:
          - id: looped
            type: agent
            prompt: Do it
            verify: {commands: [{run: "true", dir: two}]}
          - id: test
            type: agent
            prompt: Test
            changes_files: false
            output:
              type: object
              required: [kind]
              properties: {kind: {enum: [a, b]}}
"""


def sentence(step: str, directory: str, project: str = "without") -> str:
    return f"Step {step!r} runs a Verify command in {directory!r}, which {project} doesn't have."


@pytest.fixture
def projects(client: TestClient, tmp_path: Path) -> dict[str, dict]:
    made = {}
    for name in ("with", "without"):
        (tmp_path / name).mkdir()
        made[name] = make_project(client, tmp_path / name, name)
    (tmp_path / "with" / "backend").mkdir()
    return made


def overview_warnings(client: TestClient) -> list[str]:
    [found] = client.get("/api/workflows").json()
    return found["warnings"]


def check(client: TestClient, text: str) -> dict:
    by_id = client.post("/api/workflow-files/it/validate", json={"text": text}).json()
    assert client.post("/api/workflow-check", json={"id": "it", "text": text}).json() == by_id
    return by_id


def warnings_of(client: TestClient, workflows: Path, text: str) -> list[str]:
    """What the list and the check both say of a file holding the text."""
    write_workflow(workflows, "it", text)
    found = overview_warnings(client)
    assert check(client, text)["warnings"] == found
    return found


def test_only_the_project_without_the_directory_is_warned_of_and_it_can_be_dispatched(
    client: TestClient,
    cdeck_cli: CdeckCli,
    projects: dict[str, dict],
    git: FakeGit,
    workflows: Path,
    tmp_path: Path,
) -> None:
    git.make_repository(tmp_path / "without")
    updated(client, projects["without"]["id"], parallel_sessions=True)
    text = FILE.format(dir="backend")

    assert warnings_of(client, workflows, text) == [sentence("implement", "backend")]

    (tmp_path / "draft.yaml").write_text(text)
    validated = cdeck_cli.group("workflow", "validate", "draft.yaml", cwd=tmp_path)
    as_json = cdeck_cli.group("workflow", "validate", "draft.yaml", "--json", cwd=tmp_path)
    assert validated.code == as_json.code == 0
    assert validated.out.splitlines()[:2] == [
        "Valid: draft.yaml",
        f"Warning: {sentence('implement', 'backend')}",
    ]
    assert as_json.json()["warnings"] == [sentence("implement", "backend")]
    listed_json = cdeck_cli.group("workflow", "list", "--json").json()
    assert listed_json[0]["warnings"] == [sentence("implement", "backend")]

    task = client.post(
        f"/api/projects/{projects['without']['id']}/tasks", json={"title": "T"}
    ).json()
    [offered] = listed(client, task["id"])
    assert (offered["usable"], offered["unusable_reason"]) == (True, None)
    dispatched(client, task["id"], "it")


def test_steps_in_conditions_and_repeats_count(
    client: TestClient, projects: dict[str, dict], workflows: Path
) -> None:
    assert warnings_of(client, workflows, NESTED) == [
        sentence("inside", "one"),
        sentence("looped", "two"),
    ]


def test_a_file_in_the_place_of_the_directory_counts_as_missing(
    client: TestClient, projects: dict[str, dict], workflows: Path, tmp_path: Path
) -> None:
    (tmp_path / "without" / "backend").write_text("")

    assert warnings_of(client, workflows, FILE.format(dir="backend")) == [
        sentence("implement", "backend")
    ]
    assert warnings_of(client, workflows, FILE.format(dir="backend/src")) == [
        sentence("implement", "backend/src", "with"),
        sentence("implement", "backend/src"),
    ]


def test_the_default_dir_and_an_invalid_file_give_no_warning(
    client: TestClient, projects: dict[str, dict], workflows: Path
) -> None:
    assert warnings_of(client, workflows, FILE.format(dir=".")) == []
    invalid = FILE.format(dir="backend") + "nonsense: 1\n"
    assert warnings_of(client, workflows, invalid) == []
    assert check(client, invalid)["error"]
    assert check(client, "just text")["warnings"] == []


@pytest.mark.parametrize("target", ["outside", "loop"])
def test_a_link_leading_out_or_nowhere_gives_no_warning(
    client: TestClient,
    projects: dict[str, dict],
    workflows: Path,
    tmp_path: Path,
    target: str,
) -> None:
    link = tmp_path / "without" / "backend"
    link.symlink_to(tmp_path / "gone" if target == "outside" else link)

    assert warnings_of(client, workflows, FILE.format(dir="backend")) == []


def test_a_working_directory_that_is_gone_gives_no_warning(
    client: TestClient, projects: dict[str, dict], workflows: Path, tmp_path: Path
) -> None:
    (tmp_path / "without").rmdir()

    assert warnings_of(client, workflows, FILE.format(dir="backend")) == []


def test_a_path_that_cannot_be_looked_at_gives_no_warning(
    client: TestClient, projects: dict[str, dict], workflows: Path
) -> None:
    assert warnings_of(client, workflows, FILE.format(dir="a" * 300)) == []


def test_the_verify_commands_of_a_merge_steps_resolve_count(
    client: TestClient, projects: dict[str, dict], workflows: Path
) -> None:
    text = """version: 1
projects: [without]
steps:
  - {id: build, type: agent, prompt: Build}
  - {id: land, type: merge, resolve: {verify: {commands: [{run: make, dir: api}]}}}
"""

    assert warnings_of(client, workflows, text) == [sentence("land", "api")]
