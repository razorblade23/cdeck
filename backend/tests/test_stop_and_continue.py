"""Stop it and continue: a Start that stops the Session holding the busy Project."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import live_ids, moved
from httpx2 import Response
from test_archiving import archive
from test_projects import make_project
from test_resume import ended_task, resume
from test_start import start, started
from test_tasks import board, make_task, titles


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
    session_host.during_open = lambda: at_launch.append(live_ids(session_host))

    result = started(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert at_launch == [[wanted["id"]]]
    assert live_ids(session_host) == [wanted["id"]]
    assert [launch.task_id for launch in session_host.launches] == [holder["id"], wanted["id"]]
    assert (result["column"], result["has_session"]) == ("now", True)


def test_a_busy_project_is_refused_without_a_confirmation_and_nothing_is_stopped(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    _, holder, wanted = busy_project(client, tmp_path)

    refusal = start(client, wanted["id"], stop_session_task_ids=[])

    assert refusal.status_code == 409, refusal.text
    assert refusal.json()["reason"] == "project_busy"
    assert refusal.json()["holding_tasks"] == [
        {"id": holder["id"], "number": holder["number"], "title": "holder", "agent": "claude-code"}
    ]
    assert live_ids(session_host) == [holder["id"]]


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

    started(client, wanted["id"], stop_session_task_ids=[holder["id"]], **swap)

    after = client.get(f"/api/tasks/{holder['id']}").json()
    assert after["has_session"] is False
    assert (after["column"], after["finished_at"]) == (column, before["finished_at"])
    if column != "now":  # in Now, the Swap closed the gap above it
        assert (after["position"], after["updated_at"]) == (
            before["position"],
            before["updated_at"],
        )


def test_a_confirmation_changes_nothing_in_a_free_project(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    task = make_task(client, make_project(client, tmp_path)["id"])

    result = started(client, task["id"], stop_session_task_ids=[task["id"], 999])

    assert result["has_session"] is True
    assert live_ids(session_host) == [task["id"]]


@pytest.mark.parametrize("busy", [True, False], ids=["busy Project", "free Project"])
def test_a_listed_task_of_another_project_keeps_its_session(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, busy: bool
) -> None:
    _, holder, wanted = busy_project(client, tmp_path)
    if not busy:
        session_host.end(holder["id"])
    elsewhere = make_task(client, make_project(client, tmp_path, "other")["id"], "elsewhere")
    started(client, elsewhere["id"])
    moved(client, elsewhere["id"], "later")  # makes room in Now
    confirmed = [holder["id"], elsewhere["id"], 999, 2**70]  # the last two are no Task's

    started(client, wanted["id"], stop_session_task_ids=confirmed)

    assert live_ids(session_host) == sorted([wanted["id"], elsewhere["id"]])


def two_holders(
    client: TestClient, host: FakeSessionHost, tmp_path: Path
) -> tuple[int, dict, dict, dict]:
    """A Project with Sessions on the Tasks `first` and `second`, and the Task `wanted`, which has
    a conversation to Resume.
    """
    pid = make_project(client, tmp_path)["id"]
    wanted = ended_task(client, host, pid, "wanted")
    moved(client, wanted["id"], "next")
    first, second = make_task(client, pid, "first"), make_task(client, pid, "second")
    host.open(second["id"])  # opened by hand, and before the other, so that the order tells
    host.open(first["id"])
    return pid, first, second, wanted


@pytest.mark.parametrize(
    "confirmed",
    [(), ("first",), ("second",)],
    ids=["none confirmed", "only the first", "only the second"],
)
@pytest.mark.parametrize("request_", [start, resume], ids=["Start", "Resume"])
def test_unless_every_holder_is_confirmed_all_are_named_and_none_is_stopped(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    request_: Callable[..., Response],
    confirmed: tuple[str, ...],
) -> None:
    pid, first, second, wanted = two_holders(client, session_host, tmp_path)
    holders = {"first": first, "second": second}
    before, launches = board(client, pid), list(session_host.launches)

    response = request_(
        client, wanted["id"], stop_session_task_ids=[holders[name]["id"] for name in confirmed]
    )

    assert response.status_code == 409, response.text
    assert response.json() == {
        "reason": "project_busy",
        "message": "Project 'alpha' already has Sessions, on the Tasks 'first' and 'second'.",
        "project_id": pid,
        "holding_tasks": [
            {
                "id": first["id"],
                "number": first["number"],
                "title": "first",
                "agent": "claude-code",
            },
            {
                "id": second["id"],
                "number": second["number"],
                "title": "second",
                "agent": "claude-code",
            },
        ],
    }
    assert live_ids(session_host) == [first["id"], second["id"]]
    assert session_host.launches == launches
    assert board(client, pid) == before


def test_the_message_names_each_of_three_holders(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, _, _, wanted = two_holders(client, session_host, tmp_path)
    session_host.open(make_task(client, pid, "third")["id"])

    refusal = start(client, wanted["id"]).json()

    assert refusal["message"] == (
        "Project 'alpha' already has Sessions, on the Tasks 'first', 'second' and 'third'."
    )


@pytest.mark.parametrize("request_", [start, resume], ids=["Start", "Resume"])
def test_confirming_every_holder_stops_them_all_before_launching(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    request_: Callable[..., Response],
) -> None:
    _, first, second, wanted = two_holders(client, session_host, tmp_path)

    response = request_(client, wanted["id"], stop_session_task_ids=[second["id"], first["id"]])

    assert response.status_code == 200, response.text
    assert session_host.live_at_launches[-1] == [wanted["id"]]
    assert live_ids(session_host) == [wanted["id"]]


@pytest.mark.parametrize(
    "ended",
    [("first",), ("first", "second")],
    ids=["one has ended", "all have ended"],
)
@pytest.mark.parametrize("request_", [start, resume], ids=["Start", "Resume"])
def test_a_confirmed_task_that_no_longer_has_a_session_is_no_obstacle(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    request_: Callable[..., Response],
    ended: tuple[str, ...],
) -> None:
    _, first, second, wanted = two_holders(client, session_host, tmp_path)
    holders = {"first": first, "second": second}
    for name in ended:
        session_host.end(holders[name]["id"])
    session_host.stop_failure = "tmux did not answer." if len(ended) == 2 else None

    response = request_(client, wanted["id"], stop_session_task_ids=[first["id"], second["id"]])

    assert response.status_code == 200, response.text
    assert session_host.live_at_launches[-1] == [wanted["id"]]
    assert live_ids(session_host) == [wanted["id"]]


def test_a_newer_session_on_a_confirmed_task_counts_as_confirmed(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    _, holder, wanted = busy_project(client, tmp_path)
    session_host.end(holder["id"])
    session_host.open(holder["id"])

    started(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert live_ids(session_host) == [wanted["id"]]


@pytest.mark.parametrize("request_", [start, resume], ids=["Start", "Resume"])
def test_a_confirmation_naming_an_earlier_holder_is_refused_naming_the_current_one(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    request_: Callable[..., Response],
) -> None:
    pid = make_project(client, tmp_path)["id"]
    wanted = ended_task(client, session_host, pid, "wanted")
    moved(client, wanted["id"], "next")
    earlier, later = make_task(client, pid, "earlier"), make_task(client, pid, "later")
    started(client, earlier["id"])
    assert request_(client, wanted["id"]).json()["reason"] == "project_busy"
    started(client, later["id"], stop_session_task_ids=[earlier["id"]])  # from another device
    before, launches = board(client, pid), list(session_host.launches)

    response = request_(client, wanted["id"], stop_session_task_ids=[earlier["id"]])

    assert (response.status_code, response.json()["reason"]) == (409, "project_busy")
    assert response.json()["holding_tasks"] == [
        {"id": later["id"], "number": later["number"], "title": "later", "agent": "claude-code"}
    ]
    assert live_ids(session_host) == [later["id"]]
    assert session_host.launches == launches
    assert board(client, pid) == before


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
    running = live_ids(session_host)

    response = start(client, wanted["id"], stop_session_task_ids=[holder["id"]], **swap)

    assert (response.status_code, response.json()["reason"]) == (status, reason)
    assert holder["id"] in running
    assert live_ids(session_host) == running
    assert [launch.task_id for launch in session_host.launches] == [holder["id"]]
    assert board(client, pid) == before


def test_nothing_is_stopped_when_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    _, holder, wanted = busy_project(client, tmp_path)
    session_host.listing_failure = "tmux did not answer."

    response = start(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert (response.status_code, response.json()["reason"]) == (409, "launch_failed")
    session_host.listing_failure = None
    assert live_ids(session_host) == [holder["id"]]


def test_an_archived_project_is_refused_with_its_session_left_running(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder, wanted = make_task(client, pid, "holder"), make_task(client, pid, "wanted")
    archive(client, pid)
    session_host.open(holder["id"])  # opened by hand: cdeck refuses to archive over a Session

    response = start(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert (response.status_code, response.json()["reason"]) == (409, "project_archived")
    assert live_ids(session_host) == [holder["id"]]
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

    response = start(client, wanted["id"], stop_session_task_ids=[holder["id"]], **swap)

    assert (response.status_code, response.json()["reason"]) == (409, "launch_failed")
    assert response.json()["output"] == output
    assert live_ids(session_host) == []
    after = board(client, pid)
    for column in ("now", "next", "later", "done"):
        assert [(t["id"], t["position"]) for t in after[column]] == [
            (t["id"], t["position"]) for t in before[column]
        ], column


@pytest.mark.parametrize("outgoing", ["holder", "bystander"])
def test_a_confirmation_and_a_swap_work_in_one_request(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, outgoing: str
) -> None:
    pid, holder, wanted = busy_project(client, tmp_path)
    bystander = make_task(client, pid, "bystander", column="now")
    out = {"holder": holder, "bystander": bystander}[outgoing]
    swap = {"swap_out_task_id": out["id"], "swap_destination": "next"}

    started(client, wanted["id"], stop_session_task_ids=[holder["id"]], **swap)

    after = board(client, pid)
    kept = {"holder": "bystander", "bystander": "holder"}[outgoing]
    assert titles(after["now"]) == [kept, "wanted"]
    assert titles(after["next"]) == [outgoing]
    assert live_ids(session_host) == [wanted["id"]]


def test_a_session_that_cannot_be_stopped_means_nothing_is_launched_or_moved(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, holder, wanted = busy_project(client, tmp_path)
    session_host.stop_failure = "tmux did not answer."
    before = board(client, pid)

    response = start(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert (response.status_code, response.json()["reason"]) == (502, "stop_failed")
    assert [launch.task_id for launch in session_host.launches] == [holder["id"]]
    assert live_ids(session_host) == [holder["id"]]
    assert board(client, pid) == before
