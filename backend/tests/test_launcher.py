"""What the board gets from the Agent's launch adapter, over HTTP, with an adapter other than
Claude Code's; which adapter the app picks; and the models Claude Code's adapter offers and
launches with.
"""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_launcher import FakeLauncher
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from test_projects import make_project
from test_resume import resumed
from test_start import started
from test_start_comments import HEAD, linked_task, prompt_of_start
from test_starter_skills import switch
from test_tasks import make_task
from tmux_server import Tmux

from cdeck.agents.claude_code.launching import ClaudeCodeLauncher
from cdeck.agents.launcher import Launch, ModelChoice
from cdeck.agents.registry import CLAUDE_CODE, claude_code_agent
from cdeck.agents.reporting import ExchangeDestination
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import NewConversation, ResumedConversation


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> Iterator[TestClient]:
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    agents = {CLAUDE_CODE: claude_code_agent(settings, installed=True, launcher=FakeLauncher())}
    app = create_app(settings, github=github, session_host=session_host, agents=agents)
    with TestClient(app) as client:
        yield client


def test_a_new_conversation_gets_its_id_from_the_adapter_and_resume_continues_it(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "t")

    started(client, task["id"])
    session_host.end(task["id"])
    resumed(client, task["id"])

    assert [launch.conversation for launch in session_host.launches] == [
        NewConversation("chat:1", "Task T-1: t"),
        ResumedConversation("chat:1"),
    ]


def test_the_starting_prompt_invokes_a_starter_skill_as_the_adapter_says(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "t")
    switch(client, None, "review")

    started(client, task["id"], starter_skill="review")

    assert session_host.launches[-1].conversation.prompt == "use review: Task T-1: t"


def test_comments_are_left_out_of_the_prompt_by_the_adapters_maximum(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    task = linked_task(client, github, project)
    github.comment(project["github_repo"], 7, "x" * FakeLauncher.max_prompt_bytes)

    prompt = prompt_of_start(client, session_host, task)

    assert prompt == (
        f"{HEAD}\n\n1 more comment on this Issue on GitHub. Read it before implementing."
    )


@pytest.mark.parametrize("asked", ["create", "move", "promote", "start"])
def test_a_held_slot_is_said_to_be_for_a_task_whose_agent_is_starting(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, asked: str
) -> None:
    first, second = (make_project(client, tmp_path, name)["id"] for name in ("one", "two"))
    moved(client, make_task(client, first, "in Now")["id"], "now")
    opening = make_task(client, first, "opening")
    other = make_task(client, second, "other")
    idea = client.post("/api/ideas", json={"text": "an Idea", "project_id": second}).json()
    requests = {
        "create": (f"/api/projects/{second}/tasks", {"title": "new", "column": "now"}),
        "move": (f"/api/tasks/{other['id']}/move", {"column": "now", "position": 0}),
        "promote": (
            f"/api/ideas/{idea['id']}/promote",
            {"tasks": [{"title": "new", "column": "now"}]},
        ),
        "start": (f"/api/tasks/{other['id']}/start", {}),
    }
    url, body = requests[asked]
    answers: list[dict] = []
    session_host.during_launch = lambda: answers.append(client.post(url, json=body).json())

    started(client, opening["id"])

    [answer] = answers
    assert answer["reason"] == "now_slot_held"
    assert answer["message"] == (
        "A slot in Now is held for a Task whose Stand-in Agent is still starting. "
        "Try again in a few seconds."
    )


def test_the_app_launches_claude_code_with_the_extra_args_unless_given_another_adapter(
    tmux: Tmux, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The app's own Session host, on the default tmux server of the fixture's socket directory.
    monkeypatch.setenv("PATH", f"{tmux.claude.parent}:/usr/bin:/bin")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    settings = Settings(
        database_url="sqlite://",
        frontend_dist=tmp_path / "no-dist",
        claude_args="--permission-mode plan",
    )

    with TestClient(create_app(settings)) as client:
        project = make_project(client, tmp_path)
        task = make_task(client, project["id"], "t")
        started(client, task["id"])
        argv = tmux.record()["argv"]
        client.post(f"/api/tasks/{task['id']}/stop")

    assert argv[0] == "--session-id"
    assert argv[2:] == ["Task T-1: t", "--permission-mode", "plan"]


def claude_code_argv(claude_args: str, model: str | None, tmp_path: Path) -> list[str]:
    """The argv after `claude --settings <settings>` that Claude Code's adapter launches with."""
    launcher = ClaudeCodeLauncher(claude_args=claude_args, claude_command=sys.executable)
    launch = Launch(
        conversation=NewConversation("an-id", "Task: t"),
        working_dir=str(tmp_path),
        tmux="/usr/bin/tmux",
        destination=ExchangeDestination(str(tmp_path), "key", 1, 0.0),
        environment={},
        save_settings=lambda text: str(tmp_path / "settings.json"),
        model=model,
    )
    argv = launcher.command(launch).argv
    assert argv[:2] == [sys.executable, "--settings"]
    return argv[3:]


def test_claude_code_offers_its_model_aliases() -> None:
    assert ClaudeCodeLauncher.models == (
        ModelChoice("opus", "Opus"),
        ModelChoice("sonnet", "Sonnet"),
        ModelChoice("haiku", "Haiku"),
    )


def test_without_a_model_the_users_model_and_args_are_passed_as_they_are(tmp_path: Path) -> None:
    argv = claude_code_argv("--model a --verbose", None, tmp_path)

    assert argv == ["--session-id", "an-id", "Task: t", "--model", "a", "--verbose"]


def test_a_model_is_passed_to_claude_code(tmp_path: Path) -> None:
    argv = claude_code_argv("", "haiku", tmp_path)

    assert argv == ["--session-id", "an-id", "Task: t", "--model", "haiku"]


def test_a_model_is_passed_as_an_option_before_a_double_dash_of_the_users(
    tmp_path: Path,
) -> None:
    argv = claude_code_argv("--verbose -- --model a", "haiku", tmp_path)

    assert argv == [
        *("--session-id", "an-id", "Task: t"),
        *("--model", "haiku"),
        *("--verbose", "--", "--model", "a"),
    ]


@pytest.mark.parametrize("users", ["--model a", "--model=a"])
def test_a_model_replaces_the_users_model_and_keeps_their_other_args(
    tmp_path: Path, users: str
) -> None:
    argv = claude_code_argv(f"--verbose {users} --permission-mode plan", "haiku", tmp_path)

    assert argv == [
        *("--session-id", "an-id", "Task: t"),
        *("--model", "haiku"),
        *("--verbose", "--permission-mode", "plan"),
    ]


class LauncherLearningItsIds:
    """A launcher of an Agent that makes its own conversation ids, so has no
    `new_conversation_id`.
    """

    display_name = "Id-learning Agent"
    max_prompt_bytes = 2000
    models = ()

    def skill_invocation(self, skill: str) -> str:
        return f"${skill} "


def test_an_agent_that_learns_its_conversation_id_after_launch_is_started_without_one(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    launcher = LauncherLearningItsIds()
    agents = {CLAUDE_CODE: claude_code_agent(settings, installed=True, launcher=launcher)}
    app = create_app(settings, github=github, session_host=session_host, agents=agents)
    with TestClient(app) as client:
        project = make_project(client, tmp_path)
        task = make_task(client, project["id"], "t")

        started(client, task["id"])

        assert [launch.conversation for launch in session_host.launches] == [
            NewConversation(None, "Task T-1: t")
        ]
