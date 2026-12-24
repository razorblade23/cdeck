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
from helpers import link, live_ids, move, moved, open_and_sync
from httpx2 import Response
from installed_agents import installed_agents
from task_ids import forget_the_task_sequence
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
    with TestClient(
        create_app(
            settings, github=github, session_host=session_host, agents=installed_agents(settings)
        )
    ) as client:
        yield client


class Meanwhile:
    """A request made from within another one, in a thread of its own. The other goes on once this
    one has been answered or, if it is `held_back` until the other is over, after a short wait.
    """

    def __init__(self, request: Callable[[], Response], held_back: bool = False) -> None:
        # Long, as on a busy machine a request may take a while that nothing holds back.
        self._wait = 0.5 if held_back else 10
        self._responses: list[Response] = []
        self._thread = Thread(target=lambda: self._responses.append(request()))
        self.got_through: bool | None = None  # whether it finished while the other still waited

    def __call__(self) -> None:
        self._thread.start()
        self._thread.join(timeout=self._wait)
        self.got_through = not self._thread.is_alive()

    def response(self) -> Response:
        self._thread.join(timeout=30)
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
    other = Meanwhile(lambda: start(client, second["id"]), held_back=True)
    session_host.during_launch = other

    started(client, first["id"])

    refusal = other.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, reason)
    assert [launch.task_id for launch in session_host.launches] == [first["id"]]
    assert live_ids(session_host) == [first["id"]]
    assert titles(board(client, pid)["now"]) == ["first"]


def test_a_start_that_waited_gets_the_session_when_the_one_before_it_fails(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    first, second = make_task(client, pid, "first"), make_task(client, pid, "second")
    other = Meanwhile(lambda: start(client, second["id"]), held_back=True)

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
            forget_the_task_sequence(client)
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


@pytest.mark.parametrize("column", ["next", "later", "done"])
def test_a_task_swapped_out_of_now_during_the_watch_stays_out_with_its_session(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, column: str
) -> None:
    pid = make_project(client, tmp_path)["id"]
    wanted = make_task(client, pid, "wanted", column="now")
    make_task(client, pid, "b", column="now")
    c = make_task(client, pid, "c")
    body = {"column": "now", "position": 1, "swap_out_task_id": wanted["id"]}
    swap = Meanwhile(
        lambda: client.post(f"/api/tasks/{c['id']}/move", json={**body, "swap_destination": column})
    )
    session_host.during_launch = swap

    result = started(client, wanted["id"])

    assert swap.response().status_code == 200, swap.response().text
    assert (result["column"], result["has_session"]) == (column, True)
    assert result["has_conversation"] is True
    assert titles(board(client, pid)["now"]) == ["b", "c"]


@pytest.mark.parametrize("column", ["next", "later"])
def test_a_task_moved_out_of_now_during_the_watch_stays_where_it_was_moved(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, column: str
) -> None:
    pid = make_project(client, tmp_path)["id"]
    task = make_task(client, pid, column="now")
    change = Meanwhile(lambda: move(client, task["id"], column))
    session_host.during_launch = change

    result = started(client, task["id"])

    assert change.response().status_code == 200, change.response().text
    assert (result["column"], result["has_session"]) == (column, True)
    assert board(client, pid)["now"] == []


@pytest.mark.parametrize("now_full", [True, False], ids=["full Now", "room in Now"])
@pytest.mark.parametrize("open_request", [start, resume], ids=["Start", "Resume"])
def test_a_task_moved_during_the_watch_cancels_the_requests_own_move_and_swap(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    open_request: Callable[..., Response],
    now_full: bool,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    wanted = ended_task(client, session_host, pid, "wanted")
    earlier = session_host.launches[-1].conversation.id
    moved(client, wanted["id"], "next")
    a = make_task(client, pid, "a", column="now")
    swap = {}
    if now_full:
        make_task(client, pid, "b", column="now")
        swap = {"swap_out_task_id": a["id"]}
    now = titles(board(client, pid)["now"])
    change = Meanwhile(lambda: move(client, wanted["id"], "later"))
    session_host.during_launch = change

    response = open_request(client, wanted["id"], **swap)

    assert change.response().status_code == 200, change.response().text
    assert response.status_code == 200, response.text
    assert (response.json()["column"], response.json()["has_session"]) == ("later", True)
    assert titles(board(client, pid)["now"]) == now
    # The conversation of this Session is the one a later Resume continues.
    opened = session_host.launches[-1].conversation.id
    assert (opened == earlier) is (open_request is resume)
    session_host.end(wanted["id"])
    resumed(client, wanted["id"], **swap)
    assert session_host.launches[-1].conversation.id == opened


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
@pytest.mark.parametrize("reason", ["not_planned", "completed"])
def test_a_sync_during_a_start_finishes_the_task_and_does_not_end_its_session(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    when: str,
    reason: str,
) -> None:
    project = make_synced_project(client, tmp_path)
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, reason)
    syncing = Meanwhile(
        lambda: client.post(f"/api/projects/{project['id']}/sync"), held_back=when == "during_open"
    )
    within_watch(session_host, when, syncing)

    started(client, task["id"])

    # While the Session is being opened the write lock is held, and during the watch it is not.
    assert syncing.got_through is (when == "during_launch")
    assert syncing.response().json()["last_error"] is None
    [found] = board(client, project["id"])["done"]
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
    changing = Meanwhile(
        lambda: change(client, project["id"], task["id"], other["id"]),
        held_back=when == "during_open",
    )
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
@pytest.mark.parametrize("confirmed", ["first", "holder", None])
def test_a_start_overlapping_stop_it_and_continue_never_gives_two_sessions(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    when: str,
    confirmed: str | None,
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder = make_task(client, pid, "holder")
    first = make_task(client, pid, "first")
    second = make_task(client, pid, "second", column="next")
    started(client, holder["id"])
    swap = {"swap_out_task_id": first["id"]}  # for the Now that `first` will have filled
    tasks = {"holder": holder, "first": first}
    listed = [] if confirmed is None else [tasks[confirmed]["id"]]
    other = Meanwhile(
        lambda: start(client, second["id"], stop_session_task_ids=listed, **swap), held_back=True
    )
    setattr(session_host, when, other)

    started(client, first["id"], stop_session_task_ids=[holder["id"]])

    response = other.response()
    goes_through = confirmed == "first"
    assert response.status_code == (200 if goes_through else 409), response.text
    if not goes_through:
        assert response.json()["reason"] == "project_busy"
    holds = [holder, first, second] if goes_through else [holder, first]
    assert session_host.live_at_launches == [[task["id"]] for task in holds]
    assert live_ids(session_host) == [holds[-1]["id"]]


def test_the_board_cannot_change_between_the_checks_and_the_new_session_opening(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    holder, wanted = make_task(client, pid, "holder"), make_task(client, pid, "wanted")
    started(client, holder["id"])
    moved(client, holder["id"], "later")  # a Task in Now would itself refuse the archiving
    archiving = Meanwhile(lambda: client.post(f"/api/projects/{pid}/archive"), held_back=True)
    session_host.during_stop = archiving
    session_host.during_launch = archiving.response

    started(client, wanted["id"], stop_session_task_ids=[holder["id"]])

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
    confirmed = [first["id"], theirs["id"]]
    waiting = Meanwhile(
        lambda: start(client, wanted["id"], stop_session_task_ids=confirmed), held_back=True
    )
    replacements: list[dict] = []

    def delete_and_create() -> Response:
        assert client.delete(f"/api/tasks/{wanted['id']}").status_code == 204
        forget_the_task_sequence(client)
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
    assert live_ids(session_host) == [first["id"], theirs["id"]]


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
    other = Meanwhile(lambda: resume(client, second["id"]), held_back=True)
    session_host.during_launch = other
    launched = len(session_host.launches)

    response = first_request(client, first["id"])

    assert response.status_code == 200, response.text
    refusal = other.response()
    assert (refusal.status_code, refusal.json()["reason"]) == (409, reason)
    assert [launch.task_id for launch in session_host.launches[launched:]] == [first["id"]]
    assert live_ids(session_host) == [first["id"]]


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


def during_watch(session_host: FakeSessionHost, *steps: Callable[[], Response]) -> list[Response]:
    """Have the requests made, in turn and in a thread of their own, while the next launch
    watches. The list returned fills with their responses.
    """
    responses: list[Response] = []

    def run() -> Response:
        responses.extend(step() for step in steps)
        return responses[-1]

    meanwhile = Meanwhile(run)

    def hook() -> None:
        meanwhile()
        meanwhile.response()

    session_host.during_launch = hook
    return responses


def outcome(response: Response) -> tuple[int, str | None]:
    return response.status_code, None if response.is_success else response.json()["reason"]


OK = (200, None)
CREATED = (201, None)
HELD = (409, "now_slot_held")
FULL = (409, "wip_limit_reached")


def create_in_now(client: TestClient, pid: int, **swap) -> Response:
    body = {"title": "new", "column": "now", **swap}
    return client.post(f"/api/projects/{pid}/tasks", json=body)


def promote_into_now(client: TestClient, pid: int) -> Response:
    idea = client.post("/api/ideas", json={"text": "idea", "project_id": pid}).json()
    tasks = [{"title": "promoted", "column": "now"}]
    return client.post(f"/api/ideas/{idea['id']}/promote", json={"tasks": tasks})


def swap_into_now(client: TestClient, task: dict, out: dict) -> Response:
    body = {"column": "now", "position": 0, "swap_out_task_id": out["id"]}
    return client.post(f"/api/tasks/{task['id']}/move", json=body)


def column_titles(client: TestClient, pid: int) -> dict[str, list[str]]:
    shown = board(client, pid)
    return {column: sorted(titles(shown[column])) for column in ("now", "next", "later", "done")}


@pytest.fixture
def pid(client: TestClient, tmp_path: Path) -> int:
    return make_project(client, tmp_path)["id"]


@pytest.fixture
def other_pid(client: TestClient, tmp_path: Path) -> int:
    directory = tmp_path / "other"
    directory.mkdir()
    return make_project(client, directory, "other")["id"]


@pytest.mark.parametrize("open_request", [start, resume], ids=["Start", "Resume"])
def test_the_slot_a_task_is_being_opened_into_is_held_against_every_addition_to_now(
    client: TestClient,
    session_host: FakeSessionHost,
    pid: int,
    other_pid: int,
    open_request: Callable[..., Response],
) -> None:
    wanted = ended_task(client, session_host, pid, "wanted")
    moved(client, wanted["id"], "later")
    make_task(client, pid, "a", column="now")
    d, e = make_task(client, other_pid, "d"), make_task(client, other_pid, "e")
    launched = len(session_host.launches)
    attempts = during_watch(
        session_host,
        lambda: move(client, d["id"], "now"),
        lambda: create_in_now(client, other_pid),
        lambda: promote_into_now(client, other_pid),
        lambda: start(client, e["id"]),
    )

    response = open_request(client, wanted["id"])

    assert response.status_code == 200, response.text
    assert [outcome(attempt) for attempt in attempts] == [HELD] * 4
    assert attempts[0].json()["message"] == (
        "A slot in Now is held for a Task whose Claude Code is still starting. "
        "Try again in a few seconds."
    )
    assert [launch.task_id for launch in session_host.launches[launched:]] == [wanted["id"]]
    assert titles(board(client, pid)["now"]) == ["a", "wanted"]
    assert column_titles(client, other_pid)["later"] == ["d", "e"]


@pytest.mark.parametrize("busy", [True, False], ids=["Stop it and continue", "idle Project"])
def test_now_cannot_fill_up_during_the_watch_and_refuse_the_start(
    client: TestClient,
    session_host: FakeSessionHost,
    pid: int,
    other_pid: int,
    busy: bool,
) -> None:
    confirmed = []
    if busy:
        holder = make_task(client, pid, "holder")
        started(client, holder["id"])
        moved(client, holder["id"], "later")
        confirmed = [holder["id"]]
    make_task(client, pid, "a", column="now")
    wanted, other = make_task(client, pid, "wanted"), make_task(client, other_pid, "o")
    attempts = during_watch(session_host, lambda: start(client, other["id"]))

    started(client, wanted["id"], stop_session_task_ids=confirmed)

    assert [outcome(attempt) for attempt in attempts] == [HELD]
    assert live_ids(session_host) == [wanted["id"]]


def test_a_held_swap_leaves_room_only_for_another_swap(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int
) -> None:
    a = make_task(client, pid, "a", column="now")
    b = make_task(client, pid, "b", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")
    attempts = during_watch(
        session_host,
        lambda: swap_into_now(client, d, b),
        # A Swap is asked for as usual, as swapping out `a` would work.
        lambda: move(client, d["id"], "now"),
        lambda: create_in_now(client, other_pid, swap_out_task_id=b["id"]),
        lambda: swap_into_now(client, d, a),
    )

    started(client, wanted["id"], swap_out_task_id=b["id"], swap_destination="later")

    assert [outcome(attempt) for attempt in attempts] == [HELD, FULL, HELD, OK]
    assert column_titles(client, pid) == {
        "now": ["d", "wanted"],
        "next": ["a"],
        "later": ["b"],
        "done": [],
    }


def test_no_swap_is_asked_for_when_none_would_get_a_task_into_now(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, pid: int, other_pid: int
) -> None:
    a = make_task(client, pid, "a", column="now")
    b = make_task(client, pid, "b", column="now")
    wanted, theirs = make_task(client, pid, "wanted"), make_task(client, other_pid, "theirs")
    d = make_task(client, other_pid, "d")
    attempts: list[Response] = []

    def while_both_watch() -> None:
        inner = during_watch(
            session_host,
            lambda: move(client, d["id"], "now"),
            lambda: swap_into_now(client, d, a),
            lambda: swap_into_now(client, d, b),
        )
        second = Meanwhile(lambda: start(client, theirs["id"], swap_out_task_id=b["id"]))
        second()
        assert second.response().status_code == 200, second.response().text
        attempts.extend(inner)

    session_host.during_launch = while_both_watch

    started(client, wanted["id"], swap_out_task_id=a["id"])

    assert [outcome(attempt) for attempt in attempts] == [HELD] * 3
    assert sorted(titles(board(client, pid)["now"])) == ["theirs", "wanted"]


@pytest.mark.parametrize("column", ["next", "later", "done"])
def test_a_swapped_out_task_moved_during_the_watch_stays_where_it_was_moved(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int, column: str
) -> None:
    make_task(client, pid, "a", column="now")
    b = make_task(client, pid, "b", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")
    attempts = during_watch(
        session_host,
        lambda: move(client, b["id"], column),
        lambda: move(client, d["id"], "now"),
        lambda: move(client, b["id"], "now"),
    )
    destination = "next" if column == "later" else "later"

    result = started(client, wanted["id"], swap_out_task_id=b["id"], swap_destination=destination)

    assert [outcome(attempt) for attempt in attempts] == [OK, HELD, HELD]
    assert result["column"] == "now"
    after = column_titles(client, pid)
    assert after["now"] == ["a", "wanted"]
    assert after[column] == ["b"]


@pytest.mark.parametrize("taken", [True, False], ids=["room taken", "room left"])
def test_a_held_swap_happens_only_if_the_task_still_needs_the_place(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int, taken: bool
) -> None:
    a = make_task(client, pid, "a", column="now")
    b = make_task(client, pid, "b", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")
    steps = [lambda: move(client, a["id"], "next")]
    if taken:
        steps.append(lambda: move(client, d["id"], "now"))
    attempts = during_watch(session_host, *steps)

    started(client, wanted["id"], swap_out_task_id=b["id"], swap_destination="later")

    assert [outcome(attempt) for attempt in attempts] == [OK] * len(steps)
    strip = sorted(titles(board(client, pid)["now"]))
    assert strip == (["d", "wanted"] if taken else ["b", "wanted"])


@pytest.mark.parametrize("column", ["next", "done"])
def test_the_slot_is_let_go_when_the_task_being_opened_is_moved(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int, column: str
) -> None:
    make_task(client, pid, "a", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")
    attempts = during_watch(
        session_host,
        lambda: move(client, wanted["id"], column),
        lambda: move(client, d["id"], "now"),
    )

    result = started(client, wanted["id"])

    assert [outcome(attempt) for attempt in attempts] == [OK, OK]
    assert (result["column"], result["has_session"]) == (column, True)


def test_a_task_moved_away_and_back_during_the_watch_stays_where_it_was_left(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int
) -> None:
    make_task(client, pid, "a", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")
    attempts = during_watch(
        session_host,
        lambda: move(client, wanted["id"], "next"),
        lambda: move(client, wanted["id"], "later"),
        lambda: move(client, d["id"], "now"),
    )

    result = started(client, wanted["id"])

    assert [outcome(attempt) for attempt in attempts] == [OK] * 3
    assert result["column"] == "later"


def test_the_task_being_opened_counts_once_when_moved_into_now(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int
) -> None:
    make_task(client, pid, "a", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")
    attempts = during_watch(
        session_host,
        lambda: move(client, wanted["id"], "now", position=0),
        lambda: move(client, d["id"], "now"),
    )

    started(client, wanted["id"])

    assert [outcome(attempt) for attempt in attempts] == [OK, FULL]
    assert titles(board(client, pid)["now"]) == ["wanted", "a"]


def test_the_slot_is_let_go_when_the_task_being_opened_is_deleted(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int
) -> None:
    make_task(client, pid, "a", column="now")
    d = make_task(client, other_pid, "d")
    wanted = make_task(client, pid, "wanted")  # the highest id, so the next Task gets it again

    def delete_and_forget() -> Response:
        deleted = delete_stopping(client, wanted["id"])
        forget_the_task_sequence(client)
        return deleted

    attempts = during_watch(
        session_host,
        delete_and_forget,
        # With the deleted Task's id, this one must not pass for the Task the slot was held for.
        lambda: create_in_now(client, pid),
        lambda: move(client, d["id"], "now"),
    )

    response = start(client, wanted["id"])

    assert attempts[1].json()["id"] == wanted["id"]
    assert [outcome(attempt) for attempt in attempts] == [(204, None), CREATED, FULL]
    assert response.json()["reason"] == "launch_failed"


def test_a_refused_move_of_the_task_being_opened_keeps_its_slot(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int
) -> None:
    make_task(client, pid, "a", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")

    def fail_to_stop() -> Response:
        session_host.stop_failure = "tmux is stuck."
        return done_stopping(client, wanted["id"])

    attempts = during_watch(session_host, fail_to_stop, lambda: move(client, d["id"], "now"))

    result = started(client, wanted["id"])

    assert [outcome(attempt) for attempt in attempts] == [(502, "stop_failed"), HELD]
    assert result["column"] == "now"


@pytest.mark.parametrize("fails", ["launch", "stop of the other Session"])
def test_the_slot_is_let_go_when_the_request_fails(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int, fails: str
) -> None:
    holder = make_task(client, pid, "holder")
    started(client, holder["id"])
    moved(client, holder["id"], "later")
    make_task(client, pid, "a", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")
    if fails == "launch":
        session_host.launch_failure = "claude exited."
    else:
        session_host.stop_failure = "tmux is stuck."

    response = start(client, wanted["id"], stop_session_task_ids=[holder["id"]])

    assert not response.is_success
    moved(client, d["id"], "now")


def test_nothing_is_held_once_a_session_is_open(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int
) -> None:
    a = make_task(client, pid, "a", column="now")
    b = make_task(client, pid, "b", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")

    started(client, wanted["id"], swap_out_task_id=b["id"])

    assert outcome(swap_into_now(client, d, a)) == OK
    assert outcome(move(client, b["id"], "now")) == FULL


def test_opening_a_session_for_a_task_already_in_now_holds_no_further_slot(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int
) -> None:
    wanted = make_task(client, pid, "wanted", column="now")
    d = make_task(client, other_pid, "d")
    attempts = during_watch(session_host, lambda: move(client, d["id"], "now"))

    started(client, wanted["id"])

    assert [outcome(attempt) for attempt in attempts] == [OK]


def test_a_swap_asked_for_while_now_has_room_frees_no_slot(
    client: TestClient, session_host: FakeSessionHost, pid: int, other_pid: int
) -> None:
    a = make_task(client, pid, "a", column="now")
    wanted, d = make_task(client, pid, "wanted"), make_task(client, other_pid, "d")
    attempts = during_watch(session_host, lambda: move(client, d["id"], "now"))

    started(client, wanted["id"], swap_out_task_id=a["id"])

    assert [outcome(attempt) for attempt in attempts] == [HELD]
    assert titles(board(client, pid)["now"]) == ["a", "wanted"]


def test_what_leaves_now_or_stays_in_it_is_not_held_back(
    client: TestClient, session_host: FakeSessionHost, pid: int
) -> None:
    a = make_task(client, pid, "a", column="now")
    wanted = make_task(client, pid, "wanted")
    attempts = during_watch(
        session_host,
        lambda: move(client, a["id"], "now", position=0),
        lambda: move(client, a["id"], "next"),
    )

    started(client, wanted["id"])

    assert [outcome(attempt) for attempt in attempts] == [OK, OK]
