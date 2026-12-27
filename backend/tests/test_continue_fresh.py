"""Whether Continue fresh can be pressed on each live Session, as the list of them says."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from installed_agents import installed_agents
from test_codex_agent import NO_CODEX
from test_events import make_settings
from test_projects import make_project
from test_sessions import listed
from test_start import started
from test_tasks import make_task

from cdeck.agents.registry import CODEX, codex_agent
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import SessionState

AVAILABLE = {"available": True, "refusal": None, "progress": None}


@pytest.fixture
def watched(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the Session watch on for the app of `client`; `conftest.py` turns it off."""
    monkeypatch.setenv("CDECK_SESSION_WATCH_ENABLED", "true")


pytestmark = pytest.mark.usefixtures("watched")


@pytest.fixture
def pid(client: TestClient, tmp_path: Path) -> int:
    return make_project(client, tmp_path)["id"]


@pytest.fixture
def task_id(client: TestClient, pid: int) -> int:
    task = make_task(client, pid, "a")
    started(client, task["id"])
    return task["id"]


def continue_fresh(client: TestClient) -> dict:
    [session] = listed(client)
    return session["continue_fresh"]


def refused(client: TestClient) -> str:
    """The code of why it can't be pressed, which comes with words to show."""
    found = continue_fresh(client)
    assert found["available"] is False
    assert found["refusal"]["message"]
    return found["refusal"]["code"]


@pytest.mark.parametrize("state", ["ready", "working"])
def test_it_can_be_pressed_once_the_main_turn_is_over(
    client: TestClient, session_host: FakeSessionHost, task_id: int, state: SessionState
) -> None:
    # Working, as while subagents still run.
    session_host.report(task_id, state)
    session_host.report_main_turn(task_id, True)

    assert continue_fresh(client) == AVAILABLE
    assert listed(client)[0]["session_state"] == state


def test_it_cannot_be_pressed_while_the_main_turn_is_under_way(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    session_host.report(task_id, "working")
    session_host.report_main_turn(task_id, False)

    assert continue_fresh(client) == {
        "available": False,
        "refusal": {"code": "mid_turn", "message": "Wait until Claude Code has ended its turn."},
        "progress": None,
    }


@pytest.mark.parametrize("over", [True, False, None])
def test_it_cannot_be_pressed_in_needs_input(
    client: TestClient, session_host: FakeSessionHost, task_id: int, over: bool | None
) -> None:
    session_host.report(task_id, "needs_input")
    if over is not None:
        session_host.report_main_turn(task_id, over)

    assert refused(client) == "needs_input"


def test_a_session_that_does_not_report_its_main_turn_can_be_pressed_only_in_ready(
    client: TestClient, session_host: FakeSessionHost, task_id: int
) -> None:
    assert refused(client) == "mid_turn"  # it has reported nothing at all

    session_host.report(task_id, "working")
    assert refused(client) == "mid_turn"

    session_host.report(task_id, "ready")
    assert continue_fresh(client) == AVAILABLE


def test_it_cannot_be_pressed_in_an_agent_that_does_not_support_it(
    client: TestClient, session_host: FakeSessionHost, pid: int
) -> None:
    client.app.state.agents[CODEX] = codex_agent(Settings(), installed=True, launcher=NO_CODEX)
    task = make_task(client, pid, "a")
    started(client, task["id"], agent=CODEX)
    session_host.report(task["id"], "needs_input")  # the Agent is the reason given even so

    assert continue_fresh(client) == {
        "available": False,
        "refusal": {
            "code": "agent_unsupported",
            "message": "Continue fresh doesn't work with Codex yet.",
        },
        "progress": None,
    }


def test_it_cannot_be_pressed_with_the_session_watch_off(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    settings = make_settings(tmp_path, session_watch_enabled=False, allowed_hosts="testserver")
    app = create_app(
        settings, github=github, session_host=session_host, agents=installed_agents(settings)
    )
    with TestClient(app) as client:
        task = make_task(client, make_project(client, tmp_path)["id"], "a")
        started(client, task["id"])
        session_host.report(task["id"], "needs_input")  # the watch is the reason given even so

        assert refused(client) == "watch_off"
