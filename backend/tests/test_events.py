"""The event stream, which tells open pages that something changed.

TestClient waits for a response to finish, so here the app is served on a local port.
"""

import asyncio
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue

import fastapi.routing
import httpx2
import pytest
import uvicorn
from fake_condenser import FakeCondenser
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fake_skill_lister import FakeSkillLister
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import moved
from test_start import started
from test_sync import REPO, refuse_to_save_sync_errors
from test_sync_timer import wait_until
from test_sync_worktrees import with_worktrees
from test_tasks import make_task
from test_worktree_done_session_ends import done_with_session
from worktree_helpers import directory, run_once, switched_on, updated

from cdeck.agents.registry import CLAUDE_CODE, claude_code_agent
from cdeck.changes import Changes, closed_on_shutdown
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_host import Usage

WATCH_INTERVAL_SECONDS = 0.02
# Long enough for the watch to have looked several times.
QUIET_SECONDS = 0.3


class EventStream:
    """An open event stream, read as it arrives: blocks of lines, each ended by an empty one."""

    def __init__(self, port: int, headers: dict[str, str] | None = None) -> None:
        self._connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self._connection.request("GET", "/api/events", headers=headers or {})
        self._socket = self._connection.sock
        self._socket.settimeout(10)
        self.response = self._connection.getresponse()
        self._socket.settimeout(None)  # a stream may be quiet for as long as it likes
        self._blocks: Queue[list[str] | None] = Queue()  # None once the stream has ended
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        block: list[str] = []
        try:
            while line := self.response.readline():
                if line.strip():
                    block.append(line.decode().rstrip("\r\n"))
                else:
                    self._blocks.put(block)
                    block = []
        except (OSError, http.client.HTTPException):
            pass
        self._blocks.put(None)

    def next_block(self, seconds: float = 5) -> list[str] | None:
        """The next block, or None if the stream has ended. Raises Empty if neither comes."""
        return self._blocks.get(timeout=seconds)

    def expect_message(self) -> None:
        """Wait for a message, which says only that something changed."""
        block = self.next_block()
        assert block == ["data: "]

    def expect_comment(self, seconds: float = 5) -> None:
        """Wait for a comment, which a browser passes to nobody."""
        block = self.next_block(seconds)
        assert block, "the stream ended"
        assert all(line.startswith(":") for line in block)

    def expect_quiet(self, seconds: float = QUIET_SECONDS) -> None:
        with pytest.raises(Empty):
            self.next_block(seconds)

    def close(self) -> None:
        """Leave, as a page that is closed does."""
        if self._socket.fileno() != -1:
            self._socket.shutdown(socket.SHUT_RDWR)  # wakes the reader
        self._reader.join(timeout=5)
        self._connection.close()


@contextmanager
def served(app: FastAPI) -> Iterator[tuple[uvicorn.Server, int]]:
    """The app served over HTTP on a free local port, with that port."""
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, timeout_graceful_shutdown=1)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        wait_until(lambda: server.started)
        yield server, server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        assert not thread.is_alive()


def make_settings(tmp_path: Path, **changes: object) -> Settings:
    """Settings for an app that watches the Session host closely, on a database file, as the
    watch, the Syncs and the test's requests must not share a connection.
    """
    settings: dict[str, object] = {
        "database_url": f"sqlite:///{tmp_path / 'cdeck.db'}",
        "frontend_dist": tmp_path / "no-dist",
        "session_watch_enabled": True,
        "session_watch_interval_seconds": WATCH_INTERVAL_SECONDS,
        "allowed_hosts": "",
    }
    return Settings(**(settings | changes))


@pytest.fixture
def port(tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost) -> Iterator[int]:
    app = create_app(make_settings(tmp_path), github=github, session_host=session_host)
    with served(app) as (_, port):
        yield port


@contextmanager
def event_stream(port: int, headers: dict[str, str] | None = None) -> Iterator[EventStream]:
    """A stream, past the comment it opens with if it was not refused."""
    stream = EventStream(port, headers)
    try:
        if stream.response.status == 200:
            stream.expect_comment()
        yield stream
    finally:
        stream.close()


@pytest.fixture
def events(port: int) -> Iterator[EventStream]:
    with event_stream(port) as stream:
        assert stream.response.status == 200
        assert stream.response.headers["content-type"].startswith("text/event-stream")
        yield stream


def test_a_session_that_ends_is_announced(
    session_host: FakeSessionHost, events: EventStream
) -> None:
    session_host.open(1)
    events.expect_message()

    session_host.end(1)

    events.expect_message()


def test_a_session_that_appears_is_announced(
    session_host: FakeSessionHost, events: EventStream
) -> None:
    session_host.open(1)

    events.expect_message()


def test_sessions_that_become_unqueryable_and_queryable_again_are_announced(
    session_host: FakeSessionHost, events: EventStream
) -> None:
    session_host.listing_failure = "tmux did not answer"
    events.expect_message()
    # Still unqueryable, whatever it says of why: nothing a page shows as live has changed.
    session_host.listing_failure = "tmux failed: another way"
    events.expect_quiet()

    session_host.listing_failure = None

    events.expect_message()


def test_a_change_of_session_state_is_announced(
    session_host: FakeSessionHost, events: EventStream
) -> None:
    session_host.open(1)
    events.expect_message()

    session_host.report(1, "working")
    events.expect_message()

    session_host.report(1, "needs_input")
    events.expect_message()

    session_host.report(1, "working")
    events.expect_message()

    session_host.report(1, "ready")
    events.expect_message()


def test_a_change_of_usage_is_announced(session_host: FakeSessionHost, events: EventStream) -> None:
    session_host.open(1)
    events.expect_message()

    session_host.report_usage(1, Usage(8))
    events.expect_message()

    session_host.report_usage(1, Usage(8))  # said again
    events.expect_quiet()

    session_host.report_usage(1, Usage(None))
    events.expect_message()


def test_nothing_is_announced_while_nothing_changes(
    session_host: FakeSessionHost, events: EventStream
) -> None:
    session_host.open(1)
    events.expect_message()
    session_host.report(1, "ready")
    events.expect_message()

    session_host.report(1, "ready")  # said again

    events.expect_quiet()


def test_the_watch_outlives_an_unexpected_failure(
    session_host: FakeSessionHost, events: EventStream
) -> None:
    def crash() -> None:
        raise RuntimeError("boom")

    session_host.during_listing = crash
    wait_until(lambda: session_host.during_listing is None)

    session_host.open(1)

    events.expect_message()


def test_every_open_stream_is_told(port: int, session_host: FakeSessionHost) -> None:
    with event_stream(port) as one, event_stream(port) as another:
        session_host.open(1)

        one.expect_message()
        another.expect_message()


@pytest.fixture
def unwatched(tmp_path: Path, github: FakeGitHub, session_host: FakeSessionHost) -> Iterator[int]:
    """The port of an app that doesn't watch the Session host, so that all it announces comes of
    requests and Syncs.
    """
    settings = make_settings(tmp_path, session_watch_enabled=False)
    app = create_app(settings, github=github, session_host=session_host)
    with served(app) as (_, port):
        yield port


def api(port: int) -> httpx2.Client:
    return httpx2.Client(base_url=f"http://127.0.0.1:{port}/api", timeout=10)


def test_changes_made_through_the_api_are_announced(unwatched: int, tmp_path: Path) -> None:
    with api(unwatched) as client, event_stream(unwatched) as events:

        def announced(method: str, path: str, **request: object) -> dict | None:
            response = client.request(method, path, **request)
            assert response.is_success, response.text
            events.expect_message()
            return response.json() if response.content else None

        project = announced("POST", "/projects", json={"name": "p", "working_dir": str(tmp_path)})
        task = announced("POST", f"/projects/{project['id']}/tasks", json={"title": "a"})
        announced("POST", f"/tasks/{task['id']}/move", json={"column": "next", "position": 0})
        announced("PATCH", f"/tasks/{task['id']}", json={"title": "b"})
        announced("POST", f"/tasks/{task['id']}/start", json={})
        announced("POST", f"/tasks/{task['id']}/stop")
        announced("DELETE", f"/tasks/{task['id']}")
        announced("POST", "/ideas", json={"text": "an Idea"})


def test_saving_a_handoff_note_is_announced(unwatched: int, tmp_path: Path) -> None:
    with api(unwatched) as client:
        body = {"name": "p", "working_dir": str(tmp_path)}
        project = client.post("/projects", json=body).json()
        task = client.post(f"/projects/{project['id']}/tasks", json={"title": "a"}).json()
        note = f"/tasks/{task['id']}/handoff-note"

        with event_stream(unwatched) as events:
            for text in ("written", "edited", ""):  # the last clears it
                assert client.put(note, json={"text": text}).is_success

                events.expect_message()

            assert client.put(note, json={"text": "x" * 501}).status_code == 422

            events.expect_quiet()


def test_reading_and_refused_requests_are_not_announced(unwatched: int) -> None:
    with api(unwatched) as client, event_stream(unwatched) as events:
        assert client.get("/projects").is_success
        assert client.post("/ideas", json={}).status_code == 422
        assert client.post("/tasks/99/stop").status_code == 404
        assert client.post("/projects/99/sync").status_code == 404

        events.expect_quiet()


def held_fetch(github: FakeGitHub) -> tuple[threading.Event, threading.Event]:
    """Have the next read of GitHub wait. The first event says it is waiting, and setting the
    second lets it go on.
    """
    fetching, release = threading.Event(), threading.Event()
    github.during_fetch = lambda: (fetching.set(), release.wait(timeout=10))
    return fetching, release


def test_a_projects_first_sync_is_announced_once_it_is_done(
    unwatched: int, github: FakeGitHub, tmp_path: Path
) -> None:
    fetching, release = held_fetch(github)
    body = {"name": "p", "working_dir": str(tmp_path), "github_repo": "octo/repo"}
    with api(unwatched) as client, event_stream(unwatched) as events:
        assert client.post("/projects", json=body).is_success
        events.expect_message()  # the new Project
        assert fetching.wait(timeout=10)
        events.expect_quiet()

        release.set()

        events.expect_message()


def test_the_timers_syncs_are_announced(github: FakeGitHub, tmp_path: Path) -> None:
    settings = make_settings(tmp_path, session_watch_enabled=False)
    plain = create_app(settings, github=github, session_host=FakeSessionHost())
    body = {"name": "p", "working_dir": str(tmp_path), "github_repo": "octo/repo"}
    with served(plain) as (_, port), api(port) as client:
        assert client.post("/projects", json=body).is_success

    fetching, release = held_fetch(github)
    settings = make_settings(
        tmp_path,
        session_watch_enabled=False,
        sync_timer_enabled=True,
        sync_interval_seconds=3600,  # only the round at startup
    )
    app = create_app(settings, github=github, session_host=FakeSessionHost())
    with served(app) as (_, port), event_stream(port) as events:
        assert fetching.wait(timeout=10)
        events.expect_quiet()

        release.set()

        events.expect_message()


def test_a_sync_now_that_fails_after_removing_worktrees_is_announced(
    github: FakeGitHub, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    git = FakeGit(tmp_path / "data" / "worktrees")
    settings = make_settings(tmp_path, session_watch_enabled=False, allowed_hosts="testserver")
    app = create_app(settings, github=github, session_host=session_host, git=git)
    with TestClient(app) as client:
        project = switched_on(client, git, tmp_path)
        project = updated(client, project["id"], github_repo=REPO)
        [(_, failing), (_, done)] = with_worktrees(client, github, session_host, project, 1, 2)
        refuse_to_save_sync_errors(client)
    git.remove_crashes[failing] = OSError("disk on fire")
    github.close_issue(REPO, 1, "not_planned")
    github.close_issue(REPO, 2, "completed")

    settings = make_settings(tmp_path, session_watch_enabled=False)
    app = create_app(settings, github=github, session_host=session_host, git=git)
    with served(app) as (_, port), api(port) as client, event_stream(port) as events:
        response = client.post(f"/projects/{project['id']}/sync")

        assert response.status_code == 500
        events.expect_message()
        assert not done.exists()


@dataclass
class RefusedContinue:
    """A Done Task's Session holds a Project that another Task is to take over."""

    port: int
    done_id: int
    wanted_id: int
    worktree: Path | None  # the Done Task's

    def refuse(self, session_host: FakeSessionHost, action: str) -> None:
        """Stop it and continue, which stops the Session and then fails to launch."""
        session_host.launch_failure = "tmux would not"
        with api(self.port) as client:
            body = {"stop_session_task_ids": [self.done_id]}
            response = client.post(f"/tasks/{self.wanted_id}/{action}", json=body)
        assert (response.status_code, response.json()["reason"]) == (409, "launch_failed")


@contextmanager
def refused_continue(
    tmp_path: Path, session_host: FakeSessionHost, *, action: str, with_worktree: bool = True
) -> Iterator[RefusedContinue]:
    """The app without the watch, so that only the request can announce anything."""
    git = FakeGit(tmp_path / "data" / "worktrees")

    def app(**changes: object) -> FastAPI:
        settings = make_settings(tmp_path, session_watch_enabled=False, **changes)
        agent = claude_code_agent(
            settings, installed=True, condenser=FakeCondenser(), skill_lister=FakeSkillLister()
        )
        return create_app(
            settings,
            github=FakeGitHub(),
            session_host=session_host,
            agents={CLAUDE_CODE: agent},
            git=git,
        )

    with TestClient(app(allowed_hosts="testserver")) as client:
        project = switched_on(client, git, tmp_path)
        wanted = make_task(client, project["id"], "wanted")
        if action == "resume":
            run_once(client, session_host, wanted["id"])
            moved(client, wanted["id"], "next")
        if with_worktree:
            done, worktree = done_with_session(client, session_host, project, "done")
            updated(client, project["id"], parallel_sessions=False)
        else:
            updated(client, project["id"], parallel_sessions=False)
            done, worktree = make_task(client, project["id"], "done"), None
            started(client, done["id"])
            moved(client, done["id"], "done")
            assert directory(session_host) == tmp_path / "repository"
    with served(app()) as (_, port):
        yield RefusedContinue(port, done["id"], wanted["id"], worktree)


def shown_task(port: int, task_id: int) -> dict:
    with api(port) as client:
        return client.get(f"/tasks/{task_id}").json()


@pytest.mark.parametrize("action", ["start", "resume"])
def test_a_refused_continue_that_removed_a_done_tasks_worktree_is_announced(
    session_host: FakeSessionHost, tmp_path: Path, action: str
) -> None:
    with (
        refused_continue(tmp_path, session_host, action=action) as refused,
        event_stream(refused.port) as events,
    ):
        refused.refuse(session_host, action)

        events.expect_message()
        assert not refused.worktree.exists()
        assert shown_task(refused.port, refused.done_id)["worktree_path"] is None


@pytest.mark.parametrize("action", ["start", "resume"])
def test_a_refused_continue_that_marked_a_done_tasks_worktree_is_announced(
    session_host: FakeSessionHost, tmp_path: Path, action: str
) -> None:
    with refused_continue(tmp_path, session_host, action=action) as refused:
        (refused.worktree / "notes.txt").write_text("not yet committed")
        with event_stream(refused.port) as events:
            refused.refuse(session_host, action)

            events.expect_message()
            assert refused.worktree.is_dir()
            assert shown_task(refused.port, refused.done_id)["worktree_unfinished"] is True


@pytest.mark.parametrize("action", ["start", "resume"])
def test_a_refused_continue_that_changes_no_worktree_is_not_announced(
    session_host: FakeSessionHost, tmp_path: Path, action: str
) -> None:
    with (
        refused_continue(tmp_path, session_host, action=action, with_worktree=False) as refused,
        event_stream(refused.port) as events,
    ):
        refused.refuse(session_host, action)

        events.expect_quiet()


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"origin": "http://127.0.0.1:{port}"},
        {"host": "localhost", "origin": "http://localhost"},
    ],
    ids=["no-origin", "own-origin", "localhost"],
)
def test_cdecks_own_page_may_open_the_stream(port: int, headers: dict[str, str]) -> None:
    headers = {name: value.format(port=port) for name, value in headers.items()}

    with event_stream(port, headers) as events:
        assert events.response.status == 200


@pytest.mark.parametrize(
    ("headers", "reason"),
    [
        ({"host": "evil.example"}, "host_not_allowed"),
        ({"origin": "http://evil.example"}, "origin_not_allowed"),
        ({"origin": "null"}, "origin_not_allowed"),
        ({"origin": "http://127.0.0.1:1"}, "origin_not_allowed"),
    ],
    ids=["foreign-host", "foreign-origin", "null-origin", "other-port"],
)
def test_the_stream_is_refused_to_others(port: int, headers: dict[str, str], reason: str) -> None:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)

    connection.request("GET", "/api/events", headers=headers)
    response = connection.getresponse()

    assert response.status == 403
    assert json.loads(response.read())["reason"] == reason
    connection.close()


def test_a_stream_says_something_as_soon_as_it_opens(unwatched: int) -> None:
    # A proxy, such as the development one, may hold back even the answer's headers, and so keep
    # the browser from knowing it has connected, until there is something to pass on.
    stream = EventStream(unwatched)
    try:
        stream.expect_comment(seconds=2)
    finally:
        stream.close()


def test_a_quiet_stream_is_kept_alive(unwatched: int, monkeypatch) -> None:
    # FastAPI's pause between two keep-alive comments, 15 s unless shortened here.
    monkeypatch.setattr(fastapi.routing, "_PING_INTERVAL", 0.05)

    with event_stream(unwatched) as events:
        for _ in range(3):
            events.expect_comment()


def test_a_stream_is_released_when_its_client_leaves(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, session_watch_enabled=False)
    app = create_app(settings, github=FakeGitHub(), session_host=FakeSessionHost())
    with served(app) as (server, port):
        with event_stream(port):
            assert server.server_state.tasks  # the request is under way

        # Nothing has changed since, so nothing but the leaving can have ended it.
        wait_until(lambda: not server.server_state.tasks)


# The app served as `cdeck` serves it, in a process of its own, as only a process can be told to
# stop by a signal. Its shutdown would wait half a minute for a stream that doesn't end.
SERVE = """
import sys
import uvicorn
from fake_session_host import FakeSessionHost
from cdeck.config import Settings
from cdeck.main import create_app

settings = Settings(database_url="sqlite://", frontend_dist=sys.argv[1], session_watch_enabled=True)
app = create_app(settings, session_host=FakeSessionHost())
uvicorn.run(app, host="127.0.0.1", port=0, timeout_graceful_shutdown=30)
"""


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT], ids=["term", "int"])
def test_shutting_down_ends_the_streams_at_once(tmp_path: Path, stop_signal: int) -> None:
    server = subprocess.Popen(
        [sys.executable, "-c", SERVE, str(tmp_path / "no-dist")],
        cwd=tmp_path,
        env=os.environ | {"PYTHONPATH": str(Path(__file__).parent)},
        stderr=subprocess.PIPE,
        text=True,
    )
    watchdog = threading.Timer(20, server.kill)  # no read of its log may wait for ever
    watchdog.start()
    try:
        for line in server.stderr:
            if found := re.search(r"running on http://127\.0\.0\.1:(\d+)", line):
                break
        else:
            pytest.fail("the server did not start")
        with event_stream(int(found[1])) as events:
            assert events.response.status == 200

            server.send_signal(stop_signal)

            assert events.next_block() is None  # ended
            assert events.response.isclosed()  # as a whole answer, not cut off
            log = server.communicate(timeout=5)[1]
        assert "Application shutdown complete" in log
        assert "Traceback" not in log
    finally:
        watchdog.cancel()
        server.kill()
        server.wait()


def test_the_session_host_is_watched_every_second_unless_set_otherwise(monkeypatch) -> None:
    monkeypatch.delenv("CDECK_SESSION_WATCH_ENABLED", raising=False)
    monkeypatch.delenv("CDECK_SESSION_WATCH_INTERVAL_SECONDS", raising=False)

    settings = Settings(_env_file=None)

    assert settings.session_watch_enabled is True
    assert settings.session_watch_interval_seconds == 1


class SignalledWhileSetting(threading.Event):
    """An event during whose setting a signal arrives. It notes whether that had it set again
    before it was done, for which a real one's lock would wait for ever.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setting = False
        self.set_again_meanwhile = False

    def set(self) -> None:
        if self.setting:
            self.set_again_meanwhile = True
            return
        self.setting = True
        signal.raise_signal(signal.SIGINT)
        super().set()
        self.setting = False


@pytest.mark.parametrize("signalled_before", [False, True], ids=["as it ends", "after a signal"])
def test_a_further_signal_never_interrupts_the_telling_to_stop(signalled_before: bool) -> None:
    handled: list[int] = []
    stopping = SignalledWhileSetting()

    async def serve() -> None:
        with closed_on_shutdown(Changes(), stopping):
            if signalled_before:
                signal.raise_signal(signal.SIGINT)
                await asyncio.sleep(0.01)
                assert stopping.is_set()

    before = signal.signal(signal.SIGINT, lambda number, frame: handled.append(number))
    try:
        asyncio.run(serve())
    finally:
        signal.signal(signal.SIGINT, before)

    assert stopping.is_set()
    assert not stopping.set_again_meanwhile
    assert handled  # the signals still reached whoever handled them before
