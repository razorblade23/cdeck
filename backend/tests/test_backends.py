"""Backends (ADR-0028): named in cdeck's settings, and named by a Model step."""

from pathlib import Path

import pytest
import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import dispatch
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

OLLAMA = {"name": "local", "address": "http://localhost:11434", "model": "gemma4:e4b"}
MODEL_STEP = """\
version: 1
projects: [mine]
steps:
  - id: label
    type: model
    prompt: Label it.
    backend: local
    output:
      type: object
      required: [outcome]
      properties:
        outcome: {type: string, enum: [a, b]}
"""


def add(client: TestClient, **fields: object) -> dict:
    response = client.post("/api/backends", json={**OLLAMA, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def settings(client: TestClient) -> dict:
    return client.get("/api/backends").json()


def entry_for(client: TestClient, tmp_path: Path, workflows: Path, text: str = MODEL_STEP):
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    [entry] = listed(client, task["id"])
    return task, entry


def is_valid(client: TestClient) -> bool:
    """Whether the one Workflow file is valid, as the Workflows page shows it."""
    [overview] = client.get("/api/workflows").json()
    return overview["usable"]


# --- the settings --------------------------------------------------------------------------


def test_there_are_no_backends_at_first_and_the_local_cap_is_one(client: TestClient) -> None:
    assert settings(client) == {"backends": [], "local_cap": 1, "activity_backend": None}


def test_a_backend_is_added_with_a_context_size_of_16384_unless_given(client: TestClient) -> None:
    assert add(client) == {**OLLAMA, "context_size": 16384}

    assert settings(client)["backends"] == [{**OLLAMA, "context_size": 16384}]


def test_a_backend_keeps_the_context_size_it_is_given(client: TestClient) -> None:
    assert add(client, context_size=8192)["context_size"] == 8192


def test_a_backend_is_edited_and_may_be_renamed(client: TestClient) -> None:
    add(client)

    response = client.put(
        "/api/backends/local",
        json={
            "name": "ollama",
            "address": "http://box:11434",
            "model": "qwen",
            "context_size": 4096,
        },
    )

    assert response.status_code == 200, response.text
    assert settings(client)["backends"] == [
        {"name": "ollama", "address": "http://box:11434", "model": "qwen", "context_size": 4096}
    ]


def test_a_backend_is_removed(client: TestClient) -> None:
    add(client)

    assert client.delete("/api/backends/local").status_code == 204

    assert settings(client)["backends"] == []


def test_a_backend_that_is_not_set_cannot_be_edited_or_removed(client: TestClient) -> None:
    assert client.put("/api/backends/nope", json=OLLAMA).status_code == 404
    assert client.delete("/api/backends/nope").status_code == 404


def test_a_second_backend_of_a_name_is_refused(client: TestClient) -> None:
    add(client)

    response = client.post("/api/backends", json=OLLAMA)

    assert response.status_code == 409
    assert response.json()["reason"] == "backend_exists"


def test_renaming_a_backend_to_another_name_in_use_is_refused(client: TestClient) -> None:
    add(client)
    add(client, name="other")

    response = client.put("/api/backends/local", json={**OLLAMA, "name": "other"})

    assert response.status_code == 409


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "has space"},
        {"name": ""},
        {"name": "claude"},
        {"name": "local-cap"},
        {"name": "Activity-Lines"},
        {"address": "localhost:11434"},
        {"address": "ftp://box"},
        {"address": ""},
        {"model": " "},
        {"context_size": 0},
    ],
)
def test_a_backend_with_a_bad_field_is_refused(client: TestClient, bad: dict) -> None:
    response = client.post("/api/backends", json={**OLLAMA, **bad})

    assert response.status_code == 422
    assert settings(client)["backends"] == []


def test_the_local_cap_is_set_and_cannot_be_below_one(client: TestClient) -> None:
    assert client.put("/api/backends/local-cap", json={"cap": 2}).status_code == 204
    assert settings(client)["local_cap"] == 2

    assert client.put("/api/backends/local-cap", json={"cap": 0}).status_code == 422
    assert settings(client)["local_cap"] == 2


# --- Workflows that name a Backend ----------------------------------------------------------


def test_a_model_step_naming_a_backend_that_is_set_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    add(client)

    entry_for(client, tmp_path, workflows)

    assert is_valid(client)


def test_a_model_step_naming_a_backend_that_is_not_set_is_invalid_with_the_name_in_the_error(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, entry = entry_for(client, tmp_path, workflows)

    assert "'local'" in entry["unusable_reason"] and "Backend" in entry["unusable_reason"]


def test_a_model_step_naming_no_backend_is_valid_with_none_set(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, entry = entry_for(
        client, tmp_path, workflows, MODEL_STEP.replace("    backend: local\n", "")
    )

    assert entry["unusable_reason"] is None


def test_removing_a_backend_that_a_workflow_names_makes_it_invalid_and_adding_it_back_mends_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    add(client)
    entry_for(client, tmp_path, workflows)
    assert is_valid(client)

    client.delete("/api/backends/local")
    after_removal = is_valid(client)
    add(client)

    assert after_removal is False
    assert is_valid(client)


def test_renaming_a_backend_that_a_workflow_names_makes_it_invalid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    add(client)
    task, _ = entry_for(client, tmp_path, workflows)

    client.put("/api/backends/local", json={**OLLAMA, "name": "ollama"})

    [entry] = listed(client, task["id"])
    assert entry["unusable_reason"] is not None
    assert "'local'" in entry["unusable_reason"]


def test_the_error_shows_where_the_file_is_edited(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry_for(client, tmp_path, workflows)

    response = client.post("/api/workflow-files/flow/validate", json={"text": MODEL_STEP})

    assert response.status_code == 200, response.text
    assert "'local'" in response.json()["error"]


def test_a_workflow_naming_a_backend_that_is_not_set_is_not_dispatched_on_claude(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task, _ = entry_for(client, tmp_path, workflows)

    response = dispatch(client, task["id"], "flow")

    assert response.status_code == 409
    assert response.json()["reason"] == "workflow_unusable"
    assert stand_in_claude.calls(claude) == []


def test_the_workflows_page_lists_the_file_with_the_error(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry_for(client, tmp_path, workflows)

    [overview] = client.get("/api/workflows").json()

    assert overview["usable"] is False
    assert "'local'" in overview["unusable_reason"]


# --- the Activity lines setting follows its Backend, in the same commit -----------------------


def _commits_of(client: TestClient, change) -> list[dict]:
    """What the settings are at each commit `change` makes, which is given a Session."""
    from sqlalchemy import event
    from sqlmodel import Session

    from cdeck.board import backends

    engine = client.app.state.engine
    seen: list[dict] = []

    with Session(engine) as session:
        event.listen(session, "before_commit", lambda s: seen.append(_state(s)))
        change(session, backends)
    return seen


def _state(session) -> dict:
    from cdeck.board import backends

    session.flush()
    return {
        "names": sorted(b.name for b in backends.list_backends(session)),
        "setting": backends._activity_setting(session),
    }


def test_removing_the_named_backend_turns_activity_lines_off_in_the_same_commit(
    client: TestClient,
) -> None:
    add(client)
    assert client.put("/api/backends/activity-lines", json={"backend": "local"}).status_code == 204

    commits = _commits_of(client, lambda s, b: b.remove_backend(s, "local"))

    assert commits == [{"names": [], "setting": None}]  # one commit, with both changes in it
    assert settings(client)["activity_backend"] is None


def test_renaming_the_named_backend_moves_the_setting_in_the_same_commit(
    client: TestClient,
) -> None:
    add(client)
    assert client.put("/api/backends/activity-lines", json={"backend": "local"}).status_code == 204

    commits = _commits_of(
        client,
        lambda s, b: b.edit_backend(s, "local", b.Backend(**{**OLLAMA, "name": "other"})),
    )

    assert commits == [{"names": ["other"], "setting": "other"}]
    assert settings(client)["activity_backend"] == "other"


def test_removing_another_backend_leaves_the_setting_alone(client: TestClient) -> None:
    add(client)
    add(client, name="second")
    assert client.put("/api/backends/activity-lines", json={"backend": "local"}).status_code == 204

    assert client.delete("/api/backends/second").status_code == 204

    assert settings(client)["activity_backend"] == "local"
