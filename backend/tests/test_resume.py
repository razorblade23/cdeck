"""Resuming a Task's last conversation in a new Session."""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest
from fake_session_host import FakeSessionHost, Launch
from fastapi.testclient import TestClient
from helpers import live_ids, move, moved
from httpx2 import Response
from test_archiving import archive
from test_projects import make_project
from test_start import start, started
from test_tasks import board, make_task, titles

from cdeck.session_host import NewConversation, ResumedConversation

COLUMNS = ("now", "next", "later", "done")


def resume(client: TestClient, task_id: int, **options) -> Response:
    return client.post(f"/api/tasks/{task_id}/resume", json=options)


def resumed(client: TestClient, task_id: int, **options) -> dict:
    """Resume, which must succeed."""
    response = resume(client, task_id, **options)
    assert response.status_code == 200, response.text
    return response.json()


def ended_task(client: TestClient, host: FakeSessionHost, pid: int, title: str = "t") -> dict:
    """A Task whose Session was Started and has ended, leaving a conversation to Resume."""
    task = make_task(client, pid, title)
    started(client, task["id"])
    host.end(task["id"])
    return client.get(f"/api/tasks/{task['id']}").json()


def conversation_ids(host: FakeSessionHost) -> list[str]:
    return [launch.conversation.id for launch in host.launches]


def resumed_id(client: TestClient, host: FakeSessionHost, task_id: int) -> str:
    """The id of the conversation the Task has to Resume, found by Resuming it."""
    resumed(client, task_id)
    host.end(task_id)
    return host.launches[-1].conversation.id


def placed(client: TestClient, pid: int) -> dict[str, list[tuple[int, int]]]:
    """Where each Task sits on a Project's board."""
    shown = board(client, pid)
    return {column: [(t["id"], t["position"]) for t in shown[column]] for column in COLUMNS}


def refused(client: TestClient, host: FakeSessionHost, pid: int, task_id: int, **options) -> dict:
    """Resume, which must be refused with nothing launched, stopped, moved or Swapped."""
    before = board(client, pid)
    launches, running = list(host.launches), host.live_sessions()

    response = resume(client, task_id, **options)

    assert response.status_code == 409, response.text
    assert (host.launches, host.live_sessions()) == (launches, running)
    assert board(client, pid) == before
    return response.json()


def test_resume_continues_the_conversation_start_opened_without_a_new_prompt(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid)
    [chosen] = conversation_ids(session_host)

    result = resumed(client, task["id"])

    assert str(UUID(chosen)) == chosen  # `claude --session-id` takes only a UUID
    again = Launch(task["id"], str(tmp_path), ResumedConversation(chosen), agent="claude-code")
    assert session_host.launches[1:] == [again]
    assert (result["column"], result["has_session"]) == ("now", True)
    assert titles(board(client, pid)["now"]) == ["t"]


def test_each_new_conversation_gets_an_id_of_its_own(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid, "a")
    ended_task(client, session_host, pid, "b")
    started(client, task["id"])  # Start fresh

    assert len(set(conversation_ids(session_host))) == 3


def test_every_task_and_board_response_says_whether_there_is_a_conversation_to_resume(
    client: TestClient, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    fresh = make_task(client, pid, "fresh")
    task = make_task(client, pid, "task")
    assert (fresh["has_conversation"], task["has_conversation"]) == (False, False)

    assert started(client, task["id"])["has_conversation"] is True

    for column in COLUMNS:
        assert move(client, task["id"], column).json()["has_conversation"] is True
        shown = board(client, pid)
        cards = {t["title"]: t for c in COLUMNS for t in shown[c]}
        assert cards["task"]["has_conversation"] is True, column
        assert cards["fresh"]["has_conversation"] is False, column
    assert client.get(f"/api/tasks/{task['id']}").json()["has_conversation"] is True
    edited = client.patch(f"/api/tasks/{task['id']}", json={"title": "edited"})
    assert edited.json()["has_conversation"] is True


def test_a_task_with_no_conversation_has_nothing_to_resume(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder = make_task(client, pid, "holder")
    started(client, holder["id"])
    task = make_task(client, pid)

    # Said even in a busy Project, so that no Session is stopped for it.
    for options in ({}, {"stop_session_task_ids": [holder["id"]]}):
        refusal = refused(client, session_host, pid, task["id"], **options)

        assert refusal["reason"] == "nothing_to_resume"
        assert refusal["task_id"] == task["id"]


def test_a_failed_first_start_leaves_nothing_to_resume(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    session_host.launch_failure = "Claude Code exited."

    assert start(client, task["id"]).status_code == 409

    session_host.launch_failure = None
    assert client.get(f"/api/tasks/{task['id']}").json()["has_conversation"] is False
    assert refused(client, session_host, pid, task["id"])["reason"] == "nothing_to_resume"


@pytest.mark.parametrize("ended_by", ["stop", "exit"])
def test_a_task_whose_session_was_stopped_or_ended_can_be_resumed(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, ended_by: str
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    started(client, task["id"])
    if ended_by == "stop":
        assert client.post(f"/api/tasks/{task['id']}/stop").status_code == 200
    else:
        session_host.end(task["id"])

    assert resumed(client, task["id"])["has_session"] is True
    first, second = conversation_ids(session_host)
    assert first == second


def test_resume_leaves_a_task_already_in_now_where_it_is(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid, "a")
    make_task(client, make_project(client, tmp_path, "other")["id"], "b", column="now")

    result = resumed(client, task["id"])

    assert (result["position"], result["updated_at"]) == (0, task["updated_at"])
    assert titles(board(client, pid)["now"]) == ["a", "b"]


def test_resume_runs_in_the_projects_current_working_directory(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid)
    moved_to = tmp_path / "moved"
    moved_to.mkdir()
    changed = client.patch(f"/api/projects/{pid}", json={"working_dir": str(moved_to)})
    assert changed.status_code == 200, changed.text

    resumed(client, task["id"])

    assert session_host.launches[-1].working_dir == str(moved_to)


def test_resume_with_a_full_now_needs_a_swap(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid, "wanted")
    moved(client, task["id"], "later")
    a = make_task(client, pid, "a", column="now")
    make_task(client, pid, "b", column="now")

    refusal = refused(client, session_host, pid, task["id"])
    assert refusal["reason"] == "wip_limit_reached"
    assert [t["title"] for t in refusal["now_tasks"]] == ["a", "b"]

    resumed(client, task["id"], swap_out_task_id=a["id"], swap_destination="next")

    after = board(client, pid)
    assert titles(after["now"]) == ["b", "wanted"]
    assert titles(after["next"]) == ["a"]
    first, second = conversation_ids(session_host)
    assert first == second


Prepare = Callable[[TestClient, FakeSessionHost, int, dict], object]
"""Make a Resume of a Task with an ended Session refusable."""


def in_done(client: TestClient, host: FakeSessionHost, pid: int, task: dict) -> None:
    moved(client, task["id"], "done")


def full_now(client: TestClient, host: FakeSessionHost, pid: int, task: dict) -> None:
    moved(client, task["id"], "later")
    make_task(client, pid, "second in Now", column="now")  # the holder is the first


def running_already(client: TestClient, host: FakeSessionHost, pid: int, task: dict) -> None:
    host.open(task["id"])


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        (in_done, "task_done"),
        (full_now, "wip_limit_reached"),
        (running_already, "task_has_session"),
    ],
    ids=["Task in Done", "WIP limit", "Task has a Session"],
)
def test_a_refused_resume_leaves_the_other_session_running(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    prepare: Prepare,
    reason: str,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid, "wanted")
    holder = make_task(client, pid, "holder")
    started(client, holder["id"])
    prepare(client, session_host, pid, task)

    refusal = refused(client, session_host, pid, task["id"], stop_session_task_ids=[holder["id"]])

    assert refusal["reason"] == reason


def test_a_task_of_an_archived_project_cannot_be_resumed(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid)
    moved(client, task["id"], "later")  # cdeck refuses to archive with a Task in Now
    holder = make_task(client, pid, "holder")
    assert archive(client, pid).status_code == 200
    session_host.open(holder["id"])  # opened by hand: cdeck refuses to archive over a Session

    response = resume(client, task["id"], stop_session_task_ids=[holder["id"]])

    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "project_archived"
    assert live_ids(session_host) == [holder["id"]]
    assert len(session_host.launches) == 1


def test_resume_is_a_failed_launch_when_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid)
    session_host.listing_failure = "tmux is not installed."

    response = resume(client, task["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "launch_failed")
    assert response.json()["detail"] == "tmux is not installed."
    assert len(session_host.launches) == 1


def test_resume_in_a_busy_project_names_the_holder_and_can_stop_it(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid, "wanted")
    holder = make_task(client, pid, "holder")
    started(client, holder["id"])

    refusal = refused(client, session_host, pid, task["id"])
    assert refusal["reason"] == "project_busy"
    assert refusal["holding_tasks"] == [
        {"id": holder["id"], "number": holder["number"], "title": "holder", "agent": "claude-code"}
    ]

    resumed(client, task["id"], stop_session_task_ids=[holder["id"]])

    assert live_ids(session_host) == [task["id"]]
    assert session_host.live_at_launches[-1] == [task["id"]]  # stopped before the launch
    assert conversation_ids(session_host)[-1] == conversation_ids(session_host)[0]


def test_a_failed_resume_reports_claudes_output_and_changes_nothing(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid, "wanted")
    [chosen] = conversation_ids(session_host)
    moved(client, task["id"], "next")
    holder = make_task(client, pid, "holder")
    started(client, holder["id"])
    moved(client, holder["id"], "later")
    session_host.launch_failure = "Claude Code exited with status 1 right after starting."
    session_host.launch_output = f"No conversation found with session ID: {chosen}"
    before = placed(client, pid)

    response = resume(client, task["id"], stop_session_task_ids=[holder["id"]])

    assert (response.status_code, response.json()["reason"]) == (409, "launch_failed")
    assert response.json()["output"] == f"No conversation found with session ID: {chosen}"
    assert session_host.live_sessions() == []  # the other Session stays stopped
    assert placed(client, pid) == before
    session_host.launch_failure = session_host.launch_output = None
    assert resumed_id(client, session_host, task["id"]) == chosen


def test_start_fresh_sends_the_starting_prompt_and_replaces_the_conversation(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid)
    [earlier] = conversation_ids(session_host)

    started(client, task["id"])
    fresh = session_host.launches[-1].conversation
    session_host.end(task["id"])

    assert fresh == NewConversation(fresh.id, "Task T-1: t")
    assert fresh.id != earlier
    assert resumed_id(client, session_host, task["id"]) == fresh.id


def test_a_failed_start_fresh_keeps_the_earlier_conversation_resumable(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = ended_task(client, session_host, pid)
    [earlier] = conversation_ids(session_host)
    session_host.launch_failure = "Claude Code exited."

    assert start(client, task["id"]).status_code == 409

    session_host.launch_failure = None
    assert resumed_id(client, session_host, task["id"]) == earlier


def test_resuming_an_unknown_task_is_404(client: TestClient, session_host: FakeSessionHost) -> None:
    assert resume(client, 999).status_code == 404
    assert session_host.launches == []
