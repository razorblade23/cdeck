"""`cdeck workflow list` and `show`: reading Workflow files in a Session and outside one."""

from pathlib import Path

import pytest
from cdeck_cli_runner import DEFAULT_ENV, CdeckCli
from fastapi.testclient import TestClient
from test_projects import make_project
from workflow_helpers import write_workflow

STEPS = """version: 1
name: {name}
projects: [{projects}]
steps:
  - {{id: tell, type: notify, message: Hi}}
"""


@pytest.fixture
def files(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    web, docs = tmp_path / "web", tmp_path / "docs"
    web.mkdir()
    docs.mkdir()
    web_project = make_project(client, web, "web")
    make_project(client, docs, "docs")
    write_workflow(workflows, "mine", STEPS, name="Mine", projects="web")
    write_workflow(workflows, "theirs", STEPS, name="Theirs", projects="docs")
    task = client.post(f"/api/projects/{web_project['id']}/tasks", json={"title": "T"}).json()
    return {"agent_env": {**DEFAULT_ENV, "CDECK_SESSION_TASK": str(task["id"])}}


def test_an_agent_lists_only_files_naming_its_project(cdeck_cli: CdeckCli, files: dict) -> None:
    text = cdeck_cli.group("workflow", "list", env=files["agent_env"])
    as_json = cdeck_cli.group("workflow", "list", "--json", env=files["agent_env"])

    assert text.code == 0
    assert text.out.splitlines() == ["mine  Mine  Projects: web"]
    assert [w["id"] for w in as_json.json()] == ["mine"]


def test_outside_a_session_the_list_is_every_file(cdeck_cli: CdeckCli, files: dict) -> None:
    text = cdeck_cli.group("workflow", "list")
    as_json = cdeck_cli.group("workflow", "list", "--json")

    assert [line.split("  ")[0] for line in text.out.splitlines()] == ["mine", "theirs"]
    assert sorted(w["id"] for w in as_json.json()) == ["mine", "theirs"]


def test_show_gives_the_text_and_each_steps_sentence(cdeck_cli: CdeckCli, files: dict) -> None:
    text = cdeck_cli.group("workflow", "show", "mine", env=files["agent_env"])
    as_json = cdeck_cli.group("workflow", "show", "mine", "--json", env=files["agent_env"])

    assert text.code == 0
    assert "id: tell, type: notify" in text.out
    assert "  tell  Notifies you: Hi" in text.out
    assert as_json.json()["steps"] == {"tell": "Notifies you: Hi"}
    assert "id: tell" in as_json.json()["text"]


def test_outside_a_session_show_reads_a_file_of_another_project(
    cdeck_cli: CdeckCli, files: dict
) -> None:
    shown = cdeck_cli.group("workflow", "show", "theirs")

    assert shown.code == 0
    assert "Theirs" in shown.out


def test_an_agent_asking_for_a_hidden_file_gets_the_unknown_id_failure(
    cdeck_cli: CdeckCli, files: dict
) -> None:
    hidden = cdeck_cli.group("workflow", "show", "theirs", env=files["agent_env"])
    unknown = cdeck_cli.group("workflow", "show", "absent", env=files["agent_env"])

    assert hidden.code == unknown.code == 1
    assert hidden.out == unknown.out == ""
    assert hidden.err.replace("theirs", "absent") == unknown.err
    assert len(unknown.err.splitlines()) == 1


def test_kinds_lists_every_kind_grouped(cdeck_cli: CdeckCli) -> None:
    text = cdeck_cli.group("workflow", "kinds")
    as_json = cdeck_cli.group("workflow", "kinds", "--json")

    assert text.code == 0
    lines = text.out.splitlines()
    assert lines[0] == "Work:"
    assert any(line.startswith("  agent  Runs an Agent") for line in lines)
    assert {"Work:", "Decide:", "Record:", "Child Tasks:", "Ship:"} <= set(lines)
    names = {k["name"] for k in as_json.json()}
    assert {"agent", "gate", "notify", "merge", "delegate"} <= names
    assert all(f"  {name}  " in text.out for name in names)


def test_kind_shows_description_use_when_example_and_fields(cdeck_cli: CdeckCli) -> None:
    text = cdeck_cli.group("workflow", "kind", "notify")
    as_json = cdeck_cli.group("workflow", "kind", "notify", "--json")

    assert text.code == 0
    assert text.out.startswith("notify (Record)")
    assert "Use it when:" in text.out
    assert "Example:" in text.out
    assert "  message (string), required" in text.out
    body = as_json.json()
    assert body["name"] == "notify"
    assert body["use_when"] and body["examples"]
    assert [f["name"] for f in body["fields"]] == ["message"]


def test_an_unknown_kind_is_one_line_naming_the_valid_ones(cdeck_cli: CdeckCli) -> None:
    for extra in ([], ["--json"]):
        failed = cdeck_cli.group("workflow", "kind", "nope", *extra)

        assert failed.code == 1
        assert failed.out == ""
        assert len(failed.err.splitlines()) == 1
        assert "No Step kind 'nope'" in failed.err
        assert "agent" in failed.err and "gate" in failed.err


def test_patterns_lists_each_pattern_with_its_steps_and_fields_to_fill(
    cdeck_cli: CdeckCli, files: dict
) -> None:
    text = cdeck_cli.group("workflow", "patterns", env=files["agent_env"])

    assert text.code == 0
    assert "ask-me-first  Ask me first" in text.out
    assert "A Gate that asks you" in text.out
    assert "  Steps: ask (gate), by_answer (condition)" in text.out
    assert "  Fill in: ask.message, ask.answers, by_answer.cases, by_answer.otherwise" in text.out


def test_patterns_json_is_the_apis_list(cdeck_cli: CdeckCli, client: TestClient) -> None:
    as_json = cdeck_cli.group("workflow", "patterns", "--json")

    assert as_json.code == 0
    assert as_json.json() == client.get("/api/workflow-patterns").json()
    assert {"id", "name", "sentence", "steps", "empty"} <= set(as_json.json()[0])
