"""New session: a Local Task made for a Session that is sent no prompt."""

import sys
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost, Launch
from fastapi.testclient import TestClient
from helpers import live_ids
from httpx2 import Response
from task_ids import forget_the_task_sequence
from test_archiving import archive, unarchive
from test_projects import make_project
from test_resume import resume, resumed
from test_start import full_now, start
from test_start_concurrency import Meanwhile
from test_tasks import board, make_task, titles

from cdeck.agents.claude_code.launching import ClaudeCodeLauncher
from cdeck.agents.codex.launching import CodexLauncher
from cdeck.agents.launcher import Launch as AgentLaunch
from cdeck.agents.registry import CLAUDE_CODE, CODEX, claude_code_agent, codex_agent
from cdeck.agents.reporting import ExchangeDestination
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import NewConversation, ResumedConversation


def new_session(client: TestClient, project_id: int, **body) -> Response:
    return client.post(f"/api/projects/{project_id}/new-session", json=body)


def opened(client: TestClient, project_id: int, **body) -> dict:
    response = new_session(client, project_id, **body)
    assert response.status_code == 201, response.text
    return response.json()


def refused_with(client: TestClient, host: FakeSessionHost, project_id: int, **body) -> dict:
    """A New session that is refused, with nothing launched and the board as it was."""
    before = board(client, project_id)
    launches = list(host.launches)

    response = new_session(client, project_id, **body)

    assert response.status_code == 409, response.text
    assert host.launches == launches
    assert board(client, project_id) == before
    return response.json()


def test_a_new_session_makes_a_local_task_in_now_and_launches_it_with_no_prompt(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    task = opened(client, project["id"])

    assert task["title"] == "Claude Code session"
    assert (task["body"], task["column"], task["issue_number"]) == (None, "now", None)
    assert task["has_session"] is True
    [launch] = session_host.launches
    assert launch == Launch(
        task["id"],
        str(tmp_path),
        NewConversation(launch.conversation.id, None),
        agent="claude-code",
    )
    assert titles(board(client, project["id"])["now"]) == ["Claude Code session"]


def test_the_task_can_be_renamed(client: TestClient, tmp_path: Path) -> None:
    task = opened(client, make_project(client, tmp_path)["id"])

    response = client.patch(f"/api/tasks/{task['id']}", json={"title": "Mine"})

    assert response.json()["title"] == "Mine"


def test_the_chosen_model_is_launched_and_kept_and_the_default_is_used_without_one(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    client.put("/api/default-model", json={"agent": "claude-code", "model": "sonnet"})

    first = opened(client, pid, model="opus")
    client.post(f"/api/tasks/{first['id']}/stop")
    second = opened(client, pid)

    assert [launch.model for launch in session_host.launches] == ["opus", "sonnet"]
    assert first["agent"] == second["agent"] == "claude-code"


def test_an_unknown_model_is_refused_and_leaves_no_task(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]

    response = new_session(client, pid, model="no-such-model")

    assert response.status_code == 422
    assert board(client, pid)["later"] == board(client, pid)["now"] == []
    assert session_host.launches == []


def test_the_task_has_nothing_to_resume_until_a_prompt_is_reported(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = opened(client, make_project(client, tmp_path)["id"])
    assert task["has_conversation"] is False

    client.post(f"/api/tasks/{task['id']}/stop")

    assert client.get(f"/api/tasks/{task['id']}").json()["has_conversation"] is False
    refusal = resume(client, task["id"])
    assert (refusal.status_code, refusal.json()["reason"]) == (409, "nothing_to_resume")
    assert start(client, task["id"]).status_code == 200


def test_a_later_start_sends_the_ordinary_starting_prompt(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = opened(client, make_project(client, tmp_path)["id"])
    client.post(f"/api/tasks/{task['id']}/stop")
    client.patch(f"/api/tasks/{task['id']}", json={"title": "Fix it", "body": "Now."})

    start(client, task["id"])

    assert session_host.launches[-1].conversation.prompt == "Task: Fix it\n\nNow."


def test_once_a_prompt_is_reported_resume_continues_that_conversation_with_the_model(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = opened(client, make_project(client, tmp_path)["id"], model="opus")
    session_host.report_conversation(task["id"], "the-prompted-one")

    client.post(f"/api/tasks/{task['id']}/stop")

    assert client.get(f"/api/tasks/{task['id']}").json()["has_conversation"] is True
    resumed(client, task["id"])
    launch = session_host.launches[-1]
    assert launch.conversation == ResumedConversation("the-prompted-one")
    assert (launch.model, launch.agent) == ("opus", "claude-code")


def test_a_full_now_asks_for_a_swap_and_the_retry_creates_the_task_afresh(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, a, _, _ = full_now(client, tmp_path)

    refusal = refused_with(client, session_host, pid, model="haiku")
    assert refusal["reason"] == "wip_limit_reached"

    task = opened(client, pid, model="haiku", swap_out_task_id=a["id"], swap_destination="later")
    assert session_host.launches[0].model == "haiku"
    assert board(client, pid)["now"][-1]["id"] == task["id"]
    assert titles(board(client, pid)["later"]).count("a") == 1


def test_a_busy_project_asks_to_stop_it_and_continue(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    busy = make_task(client, pid, "busy")
    assert start(client, busy["id"]).status_code == 200

    refusal = refused_with(client, session_host, pid)
    assert refusal["reason"] == "project_busy"

    new = opened(client, pid, stop_session_task_ids=[busy["id"]])
    assert new["id"] != busy["id"]
    assert live_ids(session_host) == [new["id"]]
    assert board(client, pid)["later"] == []


def test_a_failed_launch_leaves_no_task_and_says_why(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, a, _, _ = full_now(client, tmp_path)
    session_host.launch_failure = "claude is not installed."
    session_host.launch_output = "boom"
    before = board(client, pid)

    refusal = refused_with(client, session_host, pid, swap_out_task_id=a["id"])

    assert refusal["reason"] == "launch_failed"
    assert refusal["detail"] == "claude is not installed."
    assert refusal["output"] == "boom"
    assert board(client, pid) == before
    session_host.launch_failure = None
    assert opened(client, pid, swap_out_task_id=a["id"])["column"] == "now"


def test_a_failed_launch_leaves_no_task_when_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    session_host.listing_failure = "tmux is not installed."

    refusal = refused_with(client, session_host, pid)

    assert refusal["reason"] == "launch_failed"


def test_a_task_that_got_the_deleted_ones_id_is_left_alone_with_its_session(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    one = make_project(client, tmp_path, "one")["id"]
    two = make_project(client, tmp_path, "two")["id"]
    wanted_id = make_task(client, one, "other")["id"] + 1  # the id the new Task is given
    replacements: list[dict] = []

    def delete_and_replace() -> Response:
        assert client.delete(f"/api/tasks/{wanted_id}?stop_session=true").status_code == 204
        forget_the_task_sequence(client)
        replacements.append(make_task(client, two, "theirs"))
        session_host.open(replacements[0]["id"])
        return client.get("/api/health")

    def overlap() -> None:
        replacing = Meanwhile(delete_and_replace)
        replacing()
        replacing.response()

    session_host.during_launch = overlap

    response = new_session(client, one)

    assert response.status_code == 404
    assert replacements[0]["id"] == wanted_id
    assert titles(board(client, two)["later"]) == ["theirs"]
    assert live_ids(session_host) == [wanted_id]


def test_a_task_whose_session_could_not_be_stopped_is_not_deleted(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    def archive_and_jam() -> None:
        session_host.stop_failure = "tmux is stuck."
        for task_id in live_ids(session_host):
            session_host.end(task_id)  # Claude Code exits just as the watch ends
        archiving = Meanwhile(lambda: archive(client, project["id"]))
        archiving()
        archiving.response()

    session_host.after_launch = archive_and_jam

    response = new_session(client, project["id"])

    assert response.status_code != 201
    session_host.stop_failure = None
    unarchive(client, project["id"])
    assert titles(board(client, project["id"])["later"]) == ["Claude Code session"]


@pytest.mark.parallel_sessions
def test_with_parallel_sessions_the_session_runs_in_a_worktree_of_the_new_task(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    task = opened(client, project["id"])

    [launch] = session_host.launches
    assert task["worktree_path"] == launch.working_dir
    assert git.branch_of(Path(launch.working_dir)) == f"cdeck/{task['id']}-claude-code-session"


@pytest.mark.parallel_sessions
def test_a_failed_launch_leaves_no_worktree(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    before = git.worktrees_of(Path(project["working_dir"]))
    session_host.launch_failure = "no"

    refused_with(client, session_host, project["id"])

    assert git.worktrees_of(Path(project["working_dir"])) == before
    assert git.branches_of(Path(project["working_dir"])) == {}


def test_an_archived_or_unknown_project_is_refused(client: TestClient) -> None:
    assert new_session(client, 999).status_code == 404


def test_codex_can_be_chosen_and_titles_the_task(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> None:
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    agents = {
        CLAUDE_CODE: claude_code_agent(settings, installed=True),
        CODEX: codex_agent(settings, installed=True),
    }
    app = create_app(settings, github=github, session_host=session_host, agents=agents)
    with TestClient(app) as client:
        pid = make_project(client, tmp_path)["id"]

        task = opened(client, pid, agent="codex")

    assert (task["title"], task["agent"]) == ("Codex session", "codex")
    [launch] = session_host.launches
    assert (launch.agent, launch.conversation) == ("codex", NewConversation(None, None))
    assert task["has_conversation"] is False


# The launch command


def launch_of(conversation, tmp_path: Path) -> AgentLaunch:
    return AgentLaunch(
        conversation=conversation,
        working_dir=str(tmp_path),
        tmux="/usr/bin/tmux",
        destination=ExchangeDestination(str(tmp_path), "key", 1, 0.0),
        environment={},
        save_settings=lambda text: str(tmp_path / "settings.json"),
    )


def test_claude_code_is_given_its_session_id_and_no_prompt(tmp_path: Path) -> None:
    launcher = ClaudeCodeLauncher(
        claude_args="--permission-mode plan", claude_command=sys.executable
    )

    argv = launcher.command(launch_of(NewConversation("an-id", None), tmp_path)).argv

    assert argv[3:] == ["--session-id", "an-id", "--permission-mode", "plan"]


def test_codex_is_given_no_prompt(tmp_path: Path) -> None:
    launcher = CodexLauncher(codex_args="--search", codex_command=sys.executable)

    with_prompt = launcher.command(launch_of(NewConversation(None, "p"), tmp_path)).argv
    without = launcher.command(launch_of(NewConversation(None, None), tmp_path)).argv

    assert with_prompt == [*without, "p"]
    assert without[-1] == "--search"
