"""Starting a Session from a Task."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost, Launch
from fastapi.testclient import TestClient
from helpers import moved
from httpx2 import Response
from installed_agents import installed_agents
from intake_helpers import sync_and_take_on
from test_archiving import archive, unarchive
from test_projects import make_project
from test_sync import REPO
from test_tasks import board, make_task, titles

from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import NewConversation


def start(client: TestClient, task_id: int, **swap) -> Response:
    return client.post(f"/api/tasks/{task_id}/start", json=swap)


def started(client: TestClient, task_id: int, **swap) -> dict:
    """Start a Session, which must succeed."""
    response = start(client, task_id, **swap)
    assert response.status_code == 200, response.text
    return response.json()


def refused(
    client: TestClient, session_host: FakeSessionHost, project_id: int, task_id: int, **swap
) -> dict:
    """Start, which must be refused with nothing launched, moved or Swapped."""
    before = board(client, project_id)
    launches = list(session_host.launches)

    response = start(client, task_id, **swap)

    assert response.status_code == 409, response.text
    assert session_host.launches == launches
    assert board(client, project_id) == before
    return response.json()


def full_now(client: TestClient, tmp_path: Path) -> tuple[int, dict, dict, dict]:
    """A Project with two Tasks in Now and a third in Later."""
    pid = make_project(client, tmp_path)["id"]
    a = make_task(client, pid, "a", column="now")
    b = make_task(client, pid, "b", column="now")
    c = make_task(client, pid, "c")
    return pid, a, b, c


def test_start_launches_claude_in_the_working_directory_and_moves_the_task_into_now(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    task = make_task(client, project["id"], "Fix the login", body="It fails.\n\nTwice.")

    result = started(client, task["id"])

    [launch] = session_host.launches
    prompt = "Task T-1: Fix the login\n\nIt fails.\n\nTwice."
    new = NewConversation(launch.conversation.id, prompt)
    assert launch == Launch(task["id"], str(tmp_path), new, agent="claude-code")
    assert result["column"] == "now"
    assert result["has_session"] is True
    assert result["attach_command"] == f"fake attach task-{task['id']}"
    after = board(client, project["id"])
    assert titles(after["now"]) == ["Fix the login"]
    assert after["later"] == []


def test_a_task_without_a_body_can_be_started(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"], "Just a title")

    started(client, task["id"])

    assert session_host.launches[0].conversation.prompt == "Task T-1: Just a title"


def test_the_prompt_of_a_linked_task_gives_the_issue_number_and_url(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    github.open_issue(REPO, 7, "Crash on save", body="Stack trace.")
    sync_and_take_on(client, project["id"])
    task = board(client, project["id"])["later"][0]

    started(client, task["id"])

    assert session_host.launches[0].conversation.prompt == (
        "Task T-1: Crash on save\n\n"
        f"GitHub Issue #7: https://github.com/{REPO}/issues/7\n\n"
        "Stack trace."
    )


def test_special_characters_in_a_task_reach_claude_unchanged(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    title = '--help "$(touch pwned)" `id`;'
    body = "  indented\r\n\ttab\n\n# not a comment \\\nand; é ✓ ${HOME} #{x};\n"
    task = make_task(client, make_project(client, tmp_path)["id"], title, body=body)

    started(client, task["id"])

    assert session_host.launches[0].conversation.prompt == f"Task T-1: {title}\n\n{body}"


def test_start_leaves_a_task_already_in_now_where_it_is(client: TestClient, tmp_path: Path) -> None:
    first = make_project(client, tmp_path, "one")["id"]
    second = make_project(client, tmp_path, "two")["id"]
    a = make_task(client, first, "a", column="now")
    make_task(client, second, "b", column="now")

    result = started(client, a["id"])

    assert result["position"] == 0
    assert result["updated_at"] == board(client, first)["now"][0]["updated_at"]
    assert titles(board(client, first)["now"]) == ["a", "b"]


def test_start_with_a_full_now_is_refused_without_a_swap(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, _, _, c = full_now(client, tmp_path)

    refusal = refused(client, session_host, pid, c["id"])

    assert refusal["reason"] == "wip_limit_reached"
    assert [t["title"] for t in refusal["now_tasks"]] == ["a", "b"]


def test_start_with_swap_fields_swaps_and_launches(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, a, _, c = full_now(client, tmp_path)

    started(client, c["id"], swap_out_task_id=a["id"], swap_destination="later")

    after = board(client, pid)
    assert titles(after["now"]) == ["b", "c"]
    assert titles(after["later"]) == ["a"]
    assert [launch.task_id for launch in session_host.launches] == [c["id"]]


@pytest.mark.parametrize(
    "swap", [{"swap_out_task_id": 999}, {"swap_destination": "now"}], ids=["unknown", "to-now"]
)
def test_start_with_invalid_swap_fields_launches_nothing(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, swap: dict
) -> None:
    pid, a, _, c = full_now(client, tmp_path)
    before = board(client, pid)

    response = start(client, c["id"], **{"swap_out_task_id": a["id"], **swap})

    assert response.status_code in (404, 422)
    assert session_host.launches == []
    assert board(client, pid) == before


def test_a_task_in_done_cannot_be_started(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, column="done")

    refusal = refused(client, session_host, pid, task["id"])

    assert refusal["reason"] == "task_done"
    assert refusal["task_id"] == task["id"]


def test_a_task_of_an_archived_project_cannot_be_started_until_it_is_unarchived(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    archive(client, pid)

    response = start(client, task["id"])

    assert response.status_code == 409
    assert response.json()["reason"] == "project_archived"
    assert session_host.launches == []
    unarchive(client, pid)
    assert titles(board(client, pid)["later"]) == ["t"]
    assert started(client, task["id"])["has_session"] is True


def test_a_task_with_a_session_cannot_be_started_again(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    started(client, task["id"])
    moved(client, task["id"], "next")  # the Session outlives the move, which Start would undo

    refusal = refused(client, session_host, pid, task["id"])

    assert refusal["reason"] == "task_has_session"
    assert refusal["task_id"] == task["id"]
    assert refusal["attach_command"] == f"fake attach task-{task['id']}"


def test_a_project_with_a_session_on_another_task_is_busy(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder = make_task(client, pid, "holder")
    started(client, holder["id"])
    moved(client, holder["id"], "later")
    a = make_task(client, pid, "a", column="now")
    make_task(client, pid, "b", column="now")
    wanted = make_task(client, pid, "wanted")

    # Busy even with a valid Swap, and nothing is Swapped.
    refusal = refused(client, session_host, pid, wanted["id"], swap_out_task_id=a["id"])

    assert refusal["reason"] == "project_busy"
    assert refusal["holding_tasks"] == [
        {"id": holder["id"], "number": holder["number"], "title": "holder", "agent": "claude-code"}
    ]
    assert "'holder'" in refusal["message"]


def test_sessions_in_different_projects_run_side_by_side(
    client: TestClient, tmp_path: Path
) -> None:
    one = make_task(client, make_project(client, tmp_path, "one")["id"], "a")
    two = make_task(client, make_project(client, tmp_path, "two")["id"], "b")

    started(client, one["id"])
    started(client, two["id"])

    strip = board(client, one["project_id"])["now"]
    assert [(t["title"], t["has_session"]) for t in strip] == [("a", True), ("b", True)]


def test_a_project_is_free_again_once_its_session_ends(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    first, second = make_task(client, pid, "first"), make_task(client, pid, "second")
    started(client, first["id"])

    session_host.end(first["id"])

    ended = board(client, pid)["now"][0]
    assert (ended["has_session"], ended["attach_command"]) == (False, None)
    assert started(client, second["id"])["has_session"] is True


def test_a_live_session_of_no_existing_task_blocks_nothing(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])
    session_host.open(999)

    assert started(client, task["id"])["has_session"] is True


def test_starting_an_unknown_task_is_404(client: TestClient, session_host: FakeSessionHost) -> None:
    assert start(client, 999).status_code == 404
    assert session_host.launches == []


def test_a_failed_launch_says_why_and_leaves_the_board_unchanged(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, a, _, c = full_now(client, tmp_path)
    session_host.launch_failure = "claude is not installed."
    before = board(client, pid)

    for swap in ({}, {"swap_destination": "done"}):
        refusal = refused(client, session_host, pid, c["id"], swap_out_task_id=a["id"], **swap)

        assert refusal["reason"] == "launch_failed"
        assert refusal["message"] == "Could not start a Session: claude is not installed."
        assert refusal["detail"] == "claude is not installed."

    assert board(client, pid) == before
    session_host.launch_failure = None
    assert started(client, c["id"], swap_out_task_id=a["id"])["has_session"] is True


@pytest.mark.parametrize("full", [False, True], ids=["room in Now", "with a Swap"])
def test_claude_exiting_early_is_refused_with_its_output_and_changes_nothing(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, full: bool
) -> None:
    if full:
        pid, a, _, task = full_now(client, tmp_path)
        swap = {"swap_out_task_id": a["id"], "swap_destination": "later"}
    else:
        pid = make_project(client, tmp_path)["id"]
        task, swap = make_task(client, pid, "c"), {}
    session_host.launch_failure = "Claude Code exited with status 1 right after starting."
    session_host.launch_output = "Error: unknown option '--nope'\n  Did you mean --model?"

    refusal = refused(client, session_host, pid, task["id"], **swap)

    assert refusal["reason"] == "launch_failed"
    assert refusal["detail"] == "Claude Code exited with status 1 right after starting."
    assert refusal["output"] == "Error: unknown option '--nope'\n  Did you mean --model?"
    assert session_host.live_sessions() == []


def test_a_failed_launch_does_not_move_a_task_into_now(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, "a", column="next")
    make_task(client, pid, "b", column="next")
    session_host.launch_failure = "no"

    refused(client, session_host, pid, task["id"])

    assert titles(board(client, pid)["next"]) == ["a", "b"]


def test_start_is_a_failed_launch_when_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    session_host.listing_failure = "tmux is not installed."

    refusal = refused(client, session_host, pid, task["id"])

    assert refusal["reason"] == "launch_failed"
    assert refusal["detail"] == "tmux is not installed."


def test_the_board_loads_and_planning_works_when_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    in_now = make_task(client, pid, "in now", column="now")
    session_host.listing_failure = "Permission denied"

    created = make_task(client, pid, "new")
    moved(client, created["id"], "next")
    edited = client.patch(f"/api/tasks/{created['id']}", json={"title": "edited"})
    shown = board(client, pid)

    assert edited.status_code == 200
    assert shown["sessions_error"] == "Permission denied"
    assert titles(shown["now"]) == ["in now"]
    assert titles(shown["next"]) == ["edited"]
    # Whether there is a Session is not known, which is not the same as there being none.
    unknown = [shown["now"][0], shown["next"][0], edited.json()]
    unknown.append(client.get(f"/api/tasks/{in_now['id']}").json())
    assert [(t["has_session"], t["attach_command"]) for t in unknown] == [(None, None)] * 4

    session_host.listing_failure = None
    assert board(client, pid)["sessions_error"] is None
    assert board(client, pid)["now"][0]["has_session"] is False


def test_every_task_and_board_response_says_whether_the_task_has_a_session(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    ids = {c: make_task(client, pid, c, column=c)["id"] for c in ("now", "next", "later", "done")}
    for task_id in ids.values():
        session_host.open(task_id)

    shown = board(client, pid)

    for column, task_id in ids.items():
        assert shown[column][0]["has_session"] is True
        assert shown[column][0]["attach_command"] == f"fake attach task-{task_id}"
        assert client.get(f"/api/tasks/{task_id}").json()["has_session"] is True
    assert moved(client, ids["next"], "later")["has_session"] is True


def test_a_live_session_shows_again_after_cdeck_restarts(
    session_host: FakeSessionHost, tmp_path: Path
) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    app = create_app(
        settings, github=FakeGitHub(), session_host=session_host, agents=installed_agents(settings)
    )
    with TestClient(app) as client:
        pid = make_project(client, tmp_path)["id"]
        task = make_task(client, pid)
        started(client, task["id"])

    app = create_app(
        settings, github=FakeGitHub(), session_host=session_host, agents=installed_agents(settings)
    )
    with TestClient(app) as client:
        assert board(client, pid)["now"][0]["has_session"] is True
