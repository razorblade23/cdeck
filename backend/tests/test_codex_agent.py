"""Codex as a second Agent chosen at Start (ADR-0030): which Agents Start offers and runs, the
default Agent setting, and the command that launches Codex.
"""

import stat
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_launcher import FakeLauncher
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids
from test_projects import make_project
from test_resume import resume, resumed
from test_start import start, started
from test_tasks import make_task

from cdeck.agents.codex.launching import CodexLauncher, codex_is_ready
from cdeck.agents.launcher import Launch, ResumedConversation
from cdeck.agents.registry import CLAUDE_CODE, CODEX, Agent, claude_code_agent, codex_agent
from cdeck.agents.reporting import ExchangeDestination
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import NewConversation, SessionHostError

NOT_INSTALLED = "not-installed"
# A Codex that is not there, so that its models are never asked of a real one.
NO_CODEX = CodexLauncher(codex_command="no-such-codex-program")


def codex_stand_in(launcher: FakeLauncher, installed: bool = True) -> Agent:
    return Agent(
        key=CODEX,
        display_name="Codex",
        newline_keys=("C-j",),
        skill_prefix="$",
        installed=installed,
        launcher=launcher,
    )


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> Iterator[TestClient]:
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    agents = {
        CLAUDE_CODE: claude_code_agent(settings, installed=True, launcher=FakeLauncher()),
        CODEX: codex_stand_in(FakeLauncher()),
        NOT_INSTALLED: Agent(
            NOT_INSTALLED, "Gone Agent", ("Enter",), "/", False, launcher=FakeLauncher()
        ),
    }
    app = create_app(settings, github=github, session_host=session_host, agents=agents)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def task(client: TestClient, tmp_path: Path) -> dict:
    return make_task(client, make_project(client, tmp_path)["id"], "t")


def set_default_agent(client: TestClient, key: str):
    return client.put("/api/default-agent", json={"agent": key})


def test_the_default_agent_is_claude_code_until_another_is_set(client: TestClient) -> None:
    assert client.get("/api/agents").json()["default"] == CLAUDE_CODE

    assert set_default_agent(client, CODEX).status_code == 204

    assert client.get("/api/agents").json()["default"] == CODEX


def test_start_with_an_agent_key_launches_that_agent_and_the_task_records_it(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    body = started(client, task["id"], agent=CODEX)

    assert body["agent"] == CODEX
    assert session_host.launches[-1].agent == CODEX


def test_the_live_sessions_list_names_the_agent_of_each(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    started(client, task["id"], agent=CODEX)

    assert [s["agent"] for s in client.get("/api/sessions").json()] == [CODEX]


def test_start_without_an_agent_key_uses_the_default_agent(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    assert started(client, task["id"])["agent"] == CLAUDE_CODE
    assert session_host.launches[-1].agent == CLAUDE_CODE
    session_host.end(task["id"])
    set_default_agent(client, CODEX)

    assert started(client, task["id"])["agent"] == CODEX
    assert session_host.launches[-1].agent == CODEX


def test_resume_runs_the_agent_of_the_last_conversation_whatever_the_default_is(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    started(client, task["id"], agent=CODEX)
    session_host.end(task["id"])
    set_default_agent(client, CLAUDE_CODE)

    assert resumed(client, task["id"])["agent"] == CODEX

    assert session_host.launches[-1].agent == CODEX
    assert isinstance(session_host.launches[-1].conversation, ResumedConversation)


def test_resume_of_a_conversation_whose_agent_is_no_longer_installed_is_refused_naming_it(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    started(client, task["id"], agent=CODEX)
    session_host.end(task["id"])
    before = client.get(f"/api/tasks/{task['id']}").json()
    agents = client.app.state.agents
    agents[CODEX] = replace(agents[CODEX], installed=False)
    launches = len(session_host.launches)

    response = resume(client, task["id"])

    assert response.status_code == 409
    assert response.json()["reason"] == "agent_not_installed"
    assert "Codex is not installed, or is not logged in" in response.json()["message"]
    assert len(session_host.launches) == launches
    assert client.get(f"/api/tasks/{task['id']}").json() == before
    assert before["agent"] == CODEX


def test_an_agent_not_installed_is_listed_as_such_and_start_with_it_is_refused(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    listed = {a["key"]: a for a in client.get("/api/agents").json()["agents"]}
    assert listed[NOT_INSTALLED]["installed"] is False
    assert listed[CODEX]["installed"] is True

    response = start(client, task["id"], agent=NOT_INSTALLED)

    assert response.status_code == 409
    assert response.json()["reason"] == "agent_not_installed"
    assert "Gone Agent is not installed" in response.json()["message"]
    assert session_host.launches == []
    assert client.get(f"/api/tasks/{task['id']}").json()["column"] != "now"


def test_an_agent_not_installed_cannot_be_the_default(client: TestClient) -> None:
    response = set_default_agent(client, NOT_INSTALLED)

    assert response.status_code == 409
    assert client.get("/api/agents").json()["default"] == CLAUDE_CODE


def test_an_unknown_agent_is_refused(client: TestClient, task: dict) -> None:
    assert start(client, task["id"], agent="nope").status_code == 422
    assert set_default_agent(client, "nope").status_code == 422


def test_a_model_the_chosen_agent_does_not_offer_is_refused(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    agents = client.app.state.agents
    agents[CODEX] = codex_agent(Settings(), installed=True, launcher=NO_CODEX)

    response = start(client, task["id"], agent=CODEX, model="opus")

    assert response.status_code == 422
    assert response.json()["reason"] == "unknown_model"
    assert session_host.launches == []


def set_default_model(client: TestClient, agent: str, model: str | None) -> None:
    body = {"agent": agent, "model": model}
    assert client.put("/api/default-model", json=body).status_code == 204


def test_each_agent_starts_with_its_own_default_model(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    set_default_model(client, CLAUDE_CODE, "stand-in-large")
    set_default_model(client, CODEX, "stand-in-small")

    started(client, task["id"], agent=CODEX)
    assert session_host.launches[-1].model == "stand-in-small"
    session_host.end(task["id"])
    started(client, task["id"], agent=CLAUDE_CODE)
    assert session_host.launches[-1].model == "stand-in-large"


def test_an_agent_with_no_default_model_of_its_own_starts_with_none(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    set_default_model(client, CLAUDE_CODE, "stand-in-large")

    started(client, task["id"], agent=CODEX)

    assert session_host.launches[-1].model is None


def test_a_default_model_no_longer_offered_is_launched_as_unset_and_kept(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    set_default_model(client, CODEX, "stand-in-large")
    agents = client.app.state.agents
    agents[CODEX] = codex_agent(Settings(), installed=True, launcher=NO_CODEX)

    started(client, task["id"], agent=CODEX)

    assert session_host.launches[-1].model is None
    codex = [a for a in client.get("/api/models").json()["agents"] if a["key"] == CODEX][0]
    assert codex["models"] == []
    assert codex["default_model"] == "stand-in-large"


def test_the_default_model_of_claude_is_not_passed_to_codex(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    client.app.state.agents[CODEX] = codex_agent(Settings(), installed=True, launcher=NO_CODEX)
    client.put("/api/default-model", json={"agent": "claude-code", "model": "stand-in-large"})

    started(client, task["id"], agent=CODEX)

    assert session_host.launches[-1].model is None
    assert session_host.launches[-1].conversation == NewConversation(None, "Task T-1: t")
    body = client.get(f"/api/tasks/{task['id']}").json()
    assert body["has_conversation"] is False  # until the Session reports its id (#404)
    session_host.end(task["id"])
    assert live_ids(session_host) == []


# The launch command


def launch_of(conversation, working_dir: str = "/work/dir") -> Launch:
    return Launch(
        conversation,
        working_dir,
        tmux="/usr/bin/tmux",
        destination=ExchangeDestination("/saved", "0" * 32, 1, 1.0),
        environment={},
        save_settings=lambda text: "unused",
    )


def argv_of(conversation, args: str = "", working_dir: str = "/work/dir") -> list[str]:
    launcher = CodexLauncher(codex_args=args, codex_command=sys.executable)
    return launcher.command(launch_of(conversation, working_dir)).argv


def test_the_launch_holds_trust_as_an_inline_table_and_skips_the_update_check() -> None:
    codex, *rest = argv_of(NewConversation(None, "Task: t"), "--model x", "/tmp/a.b/dir")

    assert rest[:5] == [
        "--no-daemon",
        "-c",
        'projects={"/tmp/a.b/dir"={trust_level="trusted"}}',
        "-c",
        "check_for_update_on_startup=false",
    ]
    assert rest[-3:] == ["--model", "x", "Task: t"]


def test_a_directory_with_quotes_or_backslashes_is_escaped_in_the_trust_table() -> None:
    argv = argv_of(NewConversation(None, "p"), working_dir='/w/"q"\\d')

    assert argv[3] == 'projects={"/w/\\"q\\"\\\\d"={trust_level="trusted"}}'


def test_resume_continues_the_conversation_with_the_same_options() -> None:
    argv = argv_of(ResumedConversation("abc"))

    assert argv[1:4] == ["resume", "abc", "--no-daemon"]
    assert "Task" not in " ".join(argv)


def test_the_prompt_may_not_hold_a_nul_or_be_too_long() -> None:
    with pytest.raises(SessionHostError, match="NUL"):
        argv_of(NewConversation(None, "a\0b"))
    with pytest.raises(SessionHostError, match="too long"):
        argv_of(NewConversation(None, "x" * 131_072))


def test_a_missing_codex_cannot_be_launched() -> None:
    launcher = CodexLauncher(codex_command="no-such-codex-program")

    with pytest.raises(SessionHostError, match="not installed"):
        launcher.command(launch_of(NewConversation(None, "p")))


def test_codex_invokes_a_skill_with_a_dollar_sign() -> None:
    assert CodexLauncher().skill_invocation("review") == "$review "


def fake_codex(directory: Path, login_exit: int) -> None:
    program = directory / "codex"
    program.write_text(f"#!/bin/sh\n[ \"$1 $2\" = 'login status' ] && exit {login_exit}\nexit 9\n")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)


@pytest.mark.heavy
def test_codex_is_installed_when_found_and_logged_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    assert not codex_is_ready()  # not found

    fake_codex(tmp_path, login_exit=1)
    assert not codex_is_ready()  # not logged in

    fake_codex(tmp_path, login_exit=0)
    assert codex_is_ready()


def test_codex_is_registered_with_a_launcher_and_the_newline_key_of_its_composer() -> None:
    agent = codex_agent(Settings(codex_args="--x"), installed=True)

    assert (agent.key, agent.display_name) == ("codex", "Codex")
    assert agent.newline_keys == ("C-j",)
    assert agent.skill_prefix == "$"
    assert agent.launcher is not None


def test_a_default_agent_that_is_no_longer_installed_gives_way_to_claude_code(
    client: TestClient, session_host: FakeSessionHost, task: dict
) -> None:
    agents = client.app.state.agents
    assert set_default_agent(client, CODEX).status_code == 204
    agents[CODEX] = replace(agents[CODEX], installed=False)

    assert client.get("/api/agents").json()["default"] == CLAUDE_CODE
    assert started(client, task["id"])["agent"] == CLAUDE_CODE  # Start is not blocked

    agents[CODEX] = replace(agents[CODEX], installed=True)
    assert client.get("/api/agents").json()["default"] == CODEX  # it was kept


@pytest.mark.heavy
def test_whether_codex_is_installed_is_found_when_asked_and_kept_a_while(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    fake_codex(tmp_path, login_exit=0)
    clock = [1000.0]
    monkeypatch.setattr("cdeck.agents.registry.time.monotonic", lambda: clock[0])
    agent = codex_agent(Settings())  # creating it asks nothing
    fake_codex(tmp_path, login_exit=1)

    assert agent.is_installed() is False  # logged out before it was first asked
    fake_codex(tmp_path, login_exit=0)
    assert agent.is_installed() is False  # kept
    clock[0] += 60
    assert agent.is_installed() is True  # noticed without a restart
