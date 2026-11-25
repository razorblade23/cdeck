"""Stop it and continue: a Start that stops the Session holding the busy Project."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from test_archiving import archive
from test_projects import make_project
from test_start import start, started
from test_tasks import board, make_task, titles


def live(session_host: FakeSessionHost) -> list[int]:
    return sorted(s.task_id for s in session_host.live_sessions())


def busy_project(client: TestClient, tmp_path: Path) -> tuple[int, dict, dict]:
    """A Project whose Session is on the Task `holder`, and the Task `wanted` to switch to."""
    pid = make_project(client, tmp_path)["id"]
    holder = make_task(client, pid, "holder")
    wanted = make_task(client, pid, "wanted")
    started(client, holder["id"])
    return pid, holder, wanted


def test_stop_it_and_continue_stops_the_other_session_before_launching(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    _, holder, wanted = busy_project(client, tmp_path)
    at_launch: list[list[int]] = []
    session_host.during_open = lambda: at_launch.append(live(session_host))

    result = started(client, wanted["id"], stop_other_session=True)

    assert at_launch == [[wanted["id"]]]
    assert live(session_host) == [wanted["id"]]
    assert [launch.task_id for launch in session_host.launches] == [holder["id"], wanted["id"]]
    assert (result["column"], result["has_session"]) == ("now", True)


def test_a_busy_project_is_refused_without_the_flag_and_nothing_is_stopped(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    _, holder, wanted = busy_project(client, tmp_path)

    refusal = start(client, wanted["id"], stop_other_session=False)

    assert refusal.status_code == 409, refusal.text
    assert refusal.json()["reason"] == "project_busy"
    assert refusal.json()["holding_task_title"] == "holder"
    assert live(session_host) == [holder["id"]]


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
def test_the_stopped_sessions_task_keeps_its_column_and_position(
    client: TestClient, tmp_path: Path, column: str
) -> None:
    pid, holder, wanted = busy_project(client, tmp_path)
    above = make_task(client, pid, "above")
    moved(client, above["id"], column, 0)
    moved(client, holder["id"], column, 1)  # not at the top, so a re-placement would show
    before = client.get(f"/api/tasks/{holder['id']}").json()
    swap = {"swap_out_task_id": above["id"]} if column == "now" else {}

    started(client, wanted["id"], stop_other_session=True, **swap)

    after = client.get(f"/api/tasks/{holder['id']}").json()
    assert after["has_session"] is False
    assert (after["column"], after["finished_at"]) == (column, before["finished_at"])
    if column != "now":  # in Now, the Swap closed the gap above it
        assert (after["position"], after["updated_at"]) == (
            before["position"],
            before["updated_at"],
        )


def test_the_flag_changes_nothing_in_a_free_project(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    assert started(client, task["id"], stop_other_session=True)["has_session"] is True
    assert live(session_host) == [task["id"]]


def test_the_flag_never_stops_a_session_in_another_project(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    _, _, wanted = busy_project(client, tmp_path)
    elsewhere = make_task(client, make_project(client, tmp_path, "other")["id"], "elsewhere")
    started(client, elsewhere["id"])
    moved(client, elsewhere["id"], "later")  # makes room in Now

    started(client, wanted["id"], stop_other_session=True)

    assert live(session_host) == sorted([wanted["id"], elsewhere["id"]])


def test_every_other_session_of_the_project_is_stopped(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, _, wanted = busy_project(client, tmp_path)
    session_host.open(make_task(client, pid, "opened by hand")["id"])

    started(client, wanted["id"], stop_other_session=True)

    assert live(session_host) == [wanted["id"]]


Prepare = Callable[[TestClient, FakeSessionHost, int, dict], dict]
"""Make a Start of the wanted Task refusable, and give the Swap fields to send with it."""


def in_done(client: TestClient, host: FakeSessionHost, pid: int, wanted: dict) -> dict:
    moved(client, wanted["id"], "done")
    return {}


def full_now(client: TestClient, host: FakeSessionHost, pid: int, wanted: dict) -> dict:
    make_task(client, pid, "second in Now", column="now")  # `holder` is the first
    return {}


def bad_swap(client: TestClient, host: FakeSessionHost, pid: int, wanted: dict) -> dict:
    full_now(client, host, pid, wanted)
    return {"swap_out_task_id": wanted["id"]}


def has_session(client: TestClient, host: FakeSessionHost, pid: int, wanted: dict) -> dict:
    host.open(wanted["id"])
    return {}


@pytest.mark.parametrize(
    ("prepare", "status", "reason"),
    [
        (in_done, 409, "task_done"),
        (full_now, 409, "wip_limit_reached"),
        (bad_swap, 422, "swap_out_not_in_now"),
        (has_session, 409, "task_has_session"),
    ],
    ids=["Task in Done", "WIP limit", "invalid Swap", "Task has a Session"],
)
def test_a_refused_request_leaves_the_other_session_running(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    prepare: Prepare,
    status: int,
    reason: str,
) -> None:
    pid, holder, wanted = busy_project(client, tmp_path)
    swap = prepare(client, session_host, pid, wanted)
    before = board(client, pid)
    running = live(session_host)

    response = start(client, wanted["id"], stop_other_session=True, **swap)

    assert (response.status_code, response.json()["reason"]) == (status, reason)
    assert holder["id"] in running
    assert live(session_host) == running
    assert [launch.task_id for launch in session_host.launches] == [holder["id"]]
    assert board(client, pid) == before


def test_nothing_is_stopped_when_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    _, holder, wanted = busy_project(client, tmp_path)
    session_host.listing_failure = "tmux did not answer."

    response = start(client, wanted["id"], stop_other_session=True)

    assert (response.status_code, response.json()["reason"]) == (409, "launch_failed")
    session_host.listing_failure = None
    assert live(session_host) == [holder["id"]]


def test_an_archived_project_is_refused_with_its_session_left_running(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder, wanted = make_task(client, pid, "holder"), make_task(client, pid, "wanted")
    archive(client, pid)
    session_host.open(holder["id"])  # opened by hand: cdeck refuses to archive over a Session

    response = start(client, wanted["id"], stop_other_session=True)

    assert (response.status_code, response.json()["reason"]) == (409, "project_archived")
    assert live(session_host) == [holder["id"]]
    assert session_host.launches == []


@pytest.mark.parametrize("output", [None, "Error: unknown option"], ids=["at once", "exit early"])
@pytest.mark.parametrize("swapping", [False, True], ids=["room in Now", "with a Swap"])
def test_a_launch_failing_after_the_stop_leaves_it_stopped_and_the_board_unchanged(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    output: str | None,
    swapping: bool,
) -> None:
    pid, holder, wanted = busy_project(client, tmp_path)
    swap = {}
    if swapping:
        full_now(client, session_host, pid, wanted)
        swap = {"swap_out_task_id": holder["id"], "swap_destination": "next"}
    session_host.launch_failure, session_host.launch_output = "Claude Code exited.", output
    before = board(client, pid)

    response = start(client, wanted["id"], stop_other_session=True, **swap)

    assert (response.status_code, response.json()["reason"]) == (409, "launch_failed")
    assert response.json()["output"] == output
    assert live(session_host) == []
    after = board(client, pid)
    for column in ("now", "next", "later", "done"):
        assert [(t["id"], t["position"]) for t in after[column]] == [
            (t["id"], t["position"]) for t in before[column]
        ], column


@pytest.mark.parametrize("outgoing", ["holder", "bystander"])
def test_the_flag_and_a_swap_work_in_one_request(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, outgoing: str
) -> None:
    pid, holder, wanted = busy_project(client, tmp_path)
    bystander = make_task(client, pid, "bystander", column="now")
    out = {"holder": holder, "bystander": bystander}[outgoing]
    swap = {"swap_out_task_id": out["id"], "swap_destination": "next"}

    started(client, wanted["id"], stop_other_session=True, **swap)

    after = board(client, pid)
    kept = {"holder": "bystander", "bystander": "holder"}[outgoing]
    assert titles(after["now"]) == [kept, "wanted"]
    assert titles(after["next"]) == [outgoing]
    assert live(session_host) == [wanted["id"]]


def test_a_session_that_cannot_be_stopped_means_nothing_is_launched_or_moved(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, holder, wanted = busy_project(client, tmp_path)
    session_host.stop_failure = "tmux did not answer."
    before = board(client, pid)

    response = start(client, wanted["id"], stop_other_session=True)

    assert (response.status_code, response.json()["reason"]) == (502, "stop_failed")
    assert [launch.task_id for launch in session_host.launches] == [holder["id"]]
    assert live(session_host) == [holder["id"]]
    assert board(client, pid) == before
