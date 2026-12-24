"""How the request for an Attempt is built, apart from starting it."""

from pathlib import Path
from typing import Any

import pytest
from fake_git import FakeGit
from fastapi.testclient import TestClient
from sqlmodel import Session
from test_projects import make_project
from test_tasks import make_task

from cdeck.agents.claude_code.stepping import ClaudeCodeStepAdapter
from cdeck.board import backends
from cdeck.board.models import Task
from cdeck.workflows import attempt_request
from cdeck.workflows.models import Run

LOCAL = backends.Backend("local", "http://localhost:11434", "stand-in-local")


def build(client: TestClient, tmp_path: Path, git: FakeGit, step: dict[str, Any]) -> dict[str, Any]:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"], "Look")
    workflow = {
        "grants": {
            "a": {"domains": ["pypi.org"], "command_minutes": 10},
            "b": {"domains": ["npmjs.org"], "web_tools": True},
        },
        "steps": [step],
    }
    run = Run(
        task_id=task["id"],
        workflow_id="w",
        workflow_name="w",
        workflow=workflow,
        task_title="Look",
        model="sonnet",
        model_agent="claude-code",
    )
    with Session(client.app.state.engine) as db:
        stored = db.get(Task, task["id"])
        assert stored is not None
        return attempt_request.build(
            db,
            run,
            stored,
            step,
            {"task.title": "Look"},
            [],
            [],
            adapters={"claude-code": ClaudeCodeStepAdapter()},
            launchers={},
            git=git,
            session_host=None,
            engine=client.app.state.engine,
        )


def test_the_prompt_is_filled_and_begins_with_the_skill(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    step = {"type": "agent", "id": "do", "skill": "tdd", "prompt": "Do {{ task.title }}."}

    request = build(client, tmp_path, git, step)

    assert request["prompt"] == "/tdd Do Look."
    assert request["skill"] == "tdd"
    assert request["directory"] == str(tmp_path)  # the Project's: the Task has no Worktree
    assert request["backend"] is None


def test_the_grants_named_add_up_and_the_steps_limits_go_over_the_defaults(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    step = {"type": "agent", "id": "do", "grants": ["a", "b"], "limits": {"minutes": 5}}

    request = build(client, tmp_path, git, step)

    assert request["grants"]["domains"] == ["pypi.org", "npmjs.org"]
    assert request["grants"]["web_tools"] is True
    assert request["grants"]["command_minutes"] == 10
    assert request["limits"] == {"minutes": 5, "usd": 5.0, "turns": None}


def test_the_model_chosen_at_dispatch_goes_over_the_steps_own(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    request = build(client, tmp_path, git, {"type": "agent", "id": "do", "model": "haiku"})

    assert request["model"] == "sonnet"


def test_a_step_on_a_local_backend_runs_its_model(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    with Session(client.app.state.engine) as db:
        backends.add_backend(db, LOCAL)

    request = build(client, tmp_path, git, {"type": "model", "id": "sum", "backend": "local"})

    assert request["model"] == "stand-in-local"
    assert request["backend"]["name"] == "local"
    assert request["no_tools"] is True


def test_a_backend_that_is_not_set_is_refused(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    step = {"type": "model", "id": "sum", "backend": "gone"}

    with pytest.raises(attempt_request.BackendNotSet, match="There is no Backend 'gone'"):
        build(client, tmp_path, git, step)
