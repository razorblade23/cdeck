"""Overlapping Starts, and changes made while a Start watches for an early exit.

Requests here overlap, so the app runs on a database file: an in-memory database has one
connection, which concurrent requests would share.
"""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Thread

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import link, move, moved, open_and_sync
from httpx2 import Response
from test_projects import make_project
from test_resume import ended_task, resume, resumed
from test_start import start, started
from test_sync import REPO, make_synced_project
from test_tasks import board, make_task, titles

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def client(
    tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost
) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cdeck.db'}", frontend_dist=tmp_path / "no-dist"
    )
    with TestClient(create_app(settings, github=github, session_host=session_host)) as client:
        yield client


class Meanwhile:
    """A request made from within another one, in a thread of its own."""

    def __init__(self, request: Callable[[], Response]) -> None:
        self._responses: list[Response] = []
        self._thread = Thread(target=lambda: self._responses.append(request()))
        self.got_through: bool | None = None  # whether it finished while the other still waited

    def __call__(self) -> None:
        self._thread.start()
        self._thread.join(timeout=0.5)  # time to get through, if nothing holds it back
        self.got_through = not self._thread.is_alive()

    def response(self) -> Response:
        self._thread.join(timeout=10)
        [only] = self._responses
        return only


@pytest.mark.parametrize(
    ("same_task", "reason"),
    [(True, "task_has_session"), (False, "project_busy")],
    ids=["one Task", "two Tasks"],
)
def test_two_starts_in_a_project_at_once_give_one_session(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    same_task: bool,
    reason: str,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    first = make_task(client, pid, "first")
    second = first if same_task else make_task(client, pid, "second")
    other = Meanwhile(lambda: start(client, second["id"]))
    session_host.during_launch = other

    started(client, first["id"])

    refusal = other.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, reason)
    assert [launch.task_id for launch in session_host.launches] == [first["id"]]
    assert [s.task_id for s in session_host.live_sessions()] == [first["id"]]
    assert titles(board(client, pid)["now"]) == ["first"]


def test_a_start_that_waited_gets_the_session_when_the_one_before_it_fails(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    first, second = make_task(client, pid, "first"), make_task(client, pid, "second")
    other = Meanwhile(lambda: start(client, second["id"]))

    def overlap() -> None:
        session_host.launch_failure = "claude exited."
        other()
        # Only the first launch fails: the other has not reached the host while this one runs.
        assert session_host.during_launch is None
        session_host.during_launch = lambda: setattr(session_host, "launch_failure", None)

    session_host.during_launch = overlap

    response = start(client, first["id"])

    assert response.json()["reason"] == "launch_failed"
    assert other.response().status_code == 200, other.response().text
    assert titles(board(client, pid)["now"]) == ["second"]


def test_the_board_can_be_changed_while_a_start_watches(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task, bystander = make_task(client, pid, "task"), make_task(client, pid, "bystander")
    change = Meanwhile(lambda: move(client, bystander["id"], "next"))
    session_host.during_launch = change

    started(client, task["id"])

    assert change.got_through is True
    assert change.response().status_code == 200, change.response().text
    after = board(client, pid)
    assert titles(after["now"]) == ["task"]
    assert titles(after["next"]) == ["bystander"]


def test_the_board_can_be_changed_while_a_start_queries_the_sessions(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task, bystander = make_task(client, pid, "task"), make_task(client, pid, "bystander")
    change = Meanwhile(lambda: move(client, bystander["id"], "next"))
    session_host.during_listing = change

    started(client, task["id"])

    assert change.got_through is True
    assert change.response().status_code == 200, change.response().text


def test_starts_in_different_projects_do_not_wait_for_each_other(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    one = make_task(client, make_project(client, tmp_path, "one")["id"], "a")
    two = make_task(client, make_project(client, tmp_path, "two")["id"], "b")
    other = Meanwhile(lambda: start(client, two["id"]))
    session_host.during_launch = other

    started(client, one["id"])

    assert other.got_through is True
    assert other.response().status_code == 200, other.response().text
    strip = board(client, one["project_id"])["now"]
    assert sorted((t["title"], t["has_session"]) for t in strip) == [("a", True), ("b", True)]


def test_a_task_moved_into_now_during_the_watch_keeps_its_place(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, "task")
    make_task(client, pid, "other", column="now")
    change = Meanwhile(lambda: move(client, task["id"], "now", position=0))
    session_host.during_launch = change

    started(client, task["id"])

    assert titles(board(client, pid)["now"]) == ["task", "other"]


def refused_after_the_watch(
    client: TestClient,
    session_host: FakeSessionHost,
    task_id: int,
    change: Callable[[], Response],
    **swap,
) -> Response:
    """Start while the board changes so that the Task can no longer be started.

    The Start must be refused, and the Session it launched stopped.
    """
    meanwhile = Meanwhile(change)
    session_host.during_launch = meanwhile
    launched = len(session_host.launches)
    response = start(client, task_id, **swap)
    assert meanwhile.response().is_success, meanwhile.response().text
    assert [launch.task_id for launch in session_host.launches[launched:]] == [task_id]
    assert session_host.live_sessions() == []
    return response


def test_now_filling_up_during_the_watch_refuses_the_start(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    make_task(client, pid, "a", column="now")
    b, wanted = make_task(client, pid, "b"), make_task(client, pid, "wanted")

    response = refused_after_the_watch(
        client, session_host, wanted["id"], lambda: move(client, b["id"], "now")
    )

    assert (response.status_code, response.json()["reason"]) == (409, "wip_limit_reached")
    assert [t["title"] for t in response.json()["now_tasks"]] == ["a", "b"]
    after = board(client, pid)
    assert titles(after["now"]) == ["a", "b"]
    assert titles(after["later"]) == ["wanted"]


def test_the_task_to_swap_out_leaving_a_full_now_during_the_watch_swaps_nothing(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    a = make_task(client, pid, "a", column="now")
    make_task(client, pid, "b", column="now")
    c, wanted = make_task(client, pid, "c"), make_task(client, pid, "wanted")

    def replace() -> Response:
        assert move(client, a["id"], "next").status_code == 200
        return move(client, c["id"], "now")

    response = refused_after_the_watch(
        client, session_host, wanted["id"], replace, swap_out_task_id=a["id"]
    )

    assert response.json()["reason"] == "swap_out_not_in_now"
    after = board(client, pid)
    assert titles(after["now"]) == ["b", "c"]
    assert titles(after["next"]) == ["a"]
    assert titles(after["later"]) == ["wanted"]


@pytest.mark.parametrize(
    ("change", "status", "reason"),
    [
        (lambda client, pid, task: client.delete(f"/api/tasks/{task}"), 404, "task_not_found"),
        (
            lambda client, pid, task: client.post(f"/api/projects/{pid}/archive"),
            409,
            "project_archived",
        ),
    ],
    ids=["deleted", "Project archived"],
)
def test_a_task_gone_or_frozen_once_the_watch_is_over_refuses_the_start(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    change: Callable[[TestClient, int, int], Response],
    status: int,
    reason: str,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    responses: list[Response] = []

    def exit_and_change() -> None:
        session_host.end(task["id"])  # Claude Code exits just as the watch ends
        meanwhile = Meanwhile(lambda: change(client, pid, task["id"]))
        meanwhile()
        responses.append(meanwhile.response())

    session_host.after_launch = exit_and_change

    response = start(client, task["id"])

    assert responses[0].is_success, responses[0].text
    assert (response.status_code, response.json()["reason"]) == (status, reason)
    assert session_host.live_sessions() == []


def test_a_task_created_in_place_of_a_deleted_one_is_not_moved_by_its_start(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, "old")
    replacements: list[dict] = []

    def replace() -> None:
        session_host.end(task["id"])

        def delete_and_create() -> Response:
            assert client.delete(f"/api/tasks/{task['id']}").status_code == 204
            replacements.append(make_task(client, pid, "new"))
            return client.get("/api/health")

        meanwhile = Meanwhile(delete_and_create)
        meanwhile()
        meanwhile.response()

    session_host.after_launch = replace

    response = start(client, task["id"])

    assert replacements[0]["id"] == task["id"]  # SQLite gives the id out again
    assert (response.status_code, response.json()["reason"]) == (404, "task_not_found")
    assert titles(board(client, pid)["later"]) == ["new"]


def test_a_task_moved_to_done_during_the_watch_stays_there_with_its_session(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    change = Meanwhile(lambda: move(client, task["id"], "done"))
    session_host.during_launch = change

    result = started(client, task["id"])

    assert change.response().status_code == 200, change.response().text
    assert (result["column"], result["has_session"]) == ("done", True)
    assert board(client, pid)["now"] == []


def test_stopping_during_the_watch_fails_the_start_and_leaves_the_board_unchanged(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    before = board(client, pid)
    stop = Meanwhile(lambda: client.post(f"/api/tasks/{task['id']}/stop"))
    session_host.during_launch = stop

    response = start(client, task["id"])

    assert stop.got_through is True
    assert stop.response().status_code == 200, stop.response().text
    assert response.json()["reason"] == "launch_failed"
    assert "stopped" in response.json()["detail"]
    assert board(client, pid) == before


def within_watch(session_host: FakeSessionHost, when: str, request: Meanwhile) -> None:
    """Make the request while the Session is being opened or watched, and have the watch last
    until it is answered.
    """
    if when == "during_open":
        session_host.during_open = request
        session_host.during_launch = request.response
    else:
        session_host.during_launch = request


@pytest.mark.parametrize("when", ["during_open", "during_launch"])
@pytest.mark.parametrize(
    ("reason", "column"), [("not_planned", "now"), ("completed", "done")], ids=str
)
def test_a_sync_during_a_start_neither_removes_the_task_nor_ends_its_session(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    when: str,
    reason: str,
    column: str,
) -> None:
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, reason)
    syncing = Meanwhile(lambda: client.post(f"/api/projects/{project['id']}/sync"))
    within_watch(session_host, when, syncing)

    started(client, task["id"])

    # While the Session is being opened the write lock is held, and during the watch it is not.
    assert syncing.got_through is (when == "during_launch")
    assert syncing.response().json()["last_error"] is None
    [found] = board(client, project["id"])[column]
    assert (found["id"], found["has_session"]) == (task["id"], True)


@pytest.mark.parametrize("when", ["during_open", "during_launch"])
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda client, pid, task, other: client.delete(f"/api/tasks/{task}"), "delete_needs_stop"),
        (
            lambda client, pid, task, other: client.post(f"/api/projects/{pid}/archive"),
            "project_has_session",
        ),
        (lambda client, pid, task, other: link(client, other, 1), "link_would_remove_session"),
    ],
    ids=["delete", "archive", "link"],
)
def test_a_change_that_would_orphan_the_session_being_started_is_refused(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    when: str,
    change: Callable[[TestClient, int, int, int], Response],
    reason: str,
) -> None:
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    other = make_task(client, project["id"], "other")
    changing = Meanwhile(lambda: change(client, project["id"], task["id"], other["id"]))
    within_watch(session_host, when, changing)

    started(client, task["id"])

    assert changing.response().json()["reason"] == reason
    [found] = board(client, project["id"])["now"]
    assert (found["id"], found["has_session"]) == (task["id"], True)


def delete_stopping(client: TestClient, task_id: int) -> Response:
    return client.delete(f"/api/tasks/{task_id}", params={"stop_session": True})


def done_stopping(client: TestClient, task_id: int) -> Response:
    body = {"column": "done", "position": 0, "stop_session": True}
    return client.post(f"/api/tasks/{task_id}/move", json=body)


@pytest.mark.parametrize(
    ("change", "left_in"),
    [(delete_stopping, []), (done_stopping, ["done"])],
    ids=["deleted", "moved to Done"],
)
def test_a_confirmed_change_that_stops_the_session_during_the_watch_is_not_undone(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    change: Callable[[TestClient, int], Response],
    left_in: list[str],
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    changing = Meanwhile(lambda: change(client, task["id"]))
    session_host.during_launch = changing

    response = start(client, task["id"])

    assert changing.response().is_success, changing.response().text
    assert response.json()["reason"] == "launch_failed"
    after = board(client, pid)
    assert [column for column in ("now", "next", "later", "done") if after[column]] == left_in
    assert session_host.live_sessions() == []


@pytest.mark.parametrize("when", ["during_stop", "during_launch"])
@pytest.mark.parametrize("flag", [True, False], ids=["flagged", "unflagged"])
def test_a_start_overlapping_stop_it_and_continue_never_gives_two_sessions(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    when: str,
    flag: bool,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder = make_task(client, pid, "holder")
    first = make_task(client, pid, "first")
    second = make_task(client, pid, "second", column="next")
    started(client, holder["id"])
    swap = {"swap_out_task_id": first["id"]}  # for the Now that `first` will have filled
    other = Meanwhile(lambda: start(client, second["id"], stop_other_session=flag, **swap))
    setattr(session_host, when, other)

    started(client, first["id"], stop_other_session=True)

    response = other.response()
    assert response.status_code == (200 if flag else 409), response.text
    if not flag:
        assert response.json()["reason"] == "project_busy"
    holds = [holder, first, second] if flag else [holder, first]
    assert session_host.live_at_launches == [[task["id"]] for task in holds]
    assert [s.task_id for s in session_host.live_sessions()] == [holds[-1]["id"]]


def test_the_board_cannot_change_between_the_checks_and_the_new_session_opening(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder, wanted = make_task(client, pid, "holder"), make_task(client, pid, "wanted")
    started(client, holder["id"])
    moved(client, holder["id"], "later")  # a Task in Now would itself refuse the archiving
    archiving = Meanwhile(lambda: client.post(f"/api/projects/{pid}/archive"))
    session_host.during_stop = archiving
    session_host.during_launch = archiving.response

    started(client, wanted["id"], stop_other_session=True)

    assert archiving.got_through is False
    assert archiving.response().json()["reason"] == "project_has_session"


def test_a_start_whose_task_id_passed_to_another_project_while_it_waited_stops_nothing(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    one = make_project(client, tmp_path, "one")["id"]
    two = make_project(client, tmp_path, "two")["id"]
    first = make_task(client, one, "first")
    theirs = make_task(client, two, "theirs")
    wanted = make_task(client, one, "wanted")  # the highest id, so the next Task gets it again
    waiting = Meanwhile(lambda: start(client, wanted["id"], stop_other_session=True))
    replacements: list[dict] = []

    def delete_and_create() -> Response:
        assert client.delete(f"/api/tasks/{wanted['id']}").status_code == 204
        replacements.append(make_task(client, two, "new"))
        return client.get("/api/health")

    def overlap() -> None:
        session_host.open(theirs["id"])
        waiting()
        replacing = Meanwhile(delete_and_create)
        replacing()
        replacing.response()

    session_host.during_launch = overlap

    started(client, first["id"])

    assert replacements[0]["id"] == wanted["id"]
    response = waiting.response()
    assert (response.status_code, response.json()["reason"]) == (404, "task_not_found")
    assert sorted(s.task_id for s in session_host.live_sessions()) == [first["id"], theirs["id"]]


def test_a_move_to_done_that_stops_the_session_once_the_watch_is_over_stands(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    changing = Meanwhile(lambda: done_stopping(client, task["id"]))
    session_host.after_launch = changing

    result = started(client, task["id"])

    assert changing.response().status_code == 200, changing.response().text
    assert (result["column"], result["has_session"]) == ("done", False)
    assert board(client, pid)["now"] == []


@pytest.mark.parametrize(
    ("same_task", "reason"),
    [(True, "task_has_session"), (False, "project_busy")],
    ids=["one Task", "two Tasks"],
)
@pytest.mark.parametrize("first_request", [start, resume], ids=["Start first", "Resume first"])
def test_a_resume_overlapping_a_start_or_a_resume_gives_one_session(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    first_request: Callable[[TestClient, int], Response],
    same_task: bool,
    reason: str,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    first = ended_task(client, session_host, pid, "first")
    moved(client, first["id"], "later")  # leaves room in Now for the second
    second = first if same_task else ended_task(client, session_host, pid, "second")
    other = Meanwhile(lambda: resume(client, second["id"]))
    session_host.during_launch = other
    launched = len(session_host.launches)

    response = first_request(client, first["id"])

    assert response.status_code == 200, response.text
    refusal = other.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, reason)
    assert [launch.task_id for launch in session_host.launches[launched:]] == [first["id"]]
    assert [s.task_id for s in session_host.live_sessions()] == [first["id"]]


def test_a_start_fresh_refused_after_the_watch_keeps_the_earlier_conversation(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    wanted = ended_task(client, session_host, pid, "wanted")
    earlier = session_host.launches[-1].conversation.id
    moved(client, wanted["id"], "later")
    make_task(client, pid, "a", column="now")
    b = make_task(client, pid, "b")

    response = refused_after_the_watch(
        client, session_host, wanted["id"], lambda: move(client, b["id"], "now")
    )

    assert response.json()["reason"] == "wip_limit_reached"
    moved(client, b["id"], "later")
    resumed(client, wanted["id"])
    assert session_host.launches[-1].conversation.id == earlier


def test_a_task_moved_to_done_during_the_watch_keeps_the_new_conversation(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid)
    change = Meanwhile(lambda: move(client, task["id"], "done"))
    session_host.during_launch = change

    result = started(client, task["id"])

    assert change.response().status_code == 200, change.response().text
    assert (result["column"], result["has_conversation"]) == ("done", True)
