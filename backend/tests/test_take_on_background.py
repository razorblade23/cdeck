"""Take on is answered at once and carried out in the background (ADR-0082), and the Task says where
that stands. Pressed over HTTP and looked at through what a page reads.

The Projects are laid out unlike this repository, one with a GitHub repo and one without.
"""

import threading
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from sqlite3 import OperationalError, connect
from time import monotonic

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub, Hold
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_intake import read, runs_of, set_parent, waiting
from test_projects import make_project
from test_sync import REPO, sync
from test_take_on import (
    GATE,
    carried_out,
    not_taken,
    press,
    shown,
    take_on,
    turn_down,
    with_parent,
)
from test_tasks import board, make_task
from track_helpers import pick
from workflow_helpers import write_workflow

from cdeck.board import finishing
from cdeck.board.models import Task
from cdeck.workflows import take_ons, taking_on
from cdeck.workflows.models import Run

Until = Callable[[Callable[[], object]], None]


@pytest.fixture
def local(client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path) -> dict:
    """A Project without a GitHub repo."""
    return _project(client, git, tmp_path, workflows, "ledger", None)


@pytest.fixture
def linked(client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path) -> dict:
    """A Project with a GitHub repo."""
    return _project(client, git, tmp_path, workflows, "almanac", REPO)


def _project(client, git, tmp_path, workflows, name, repo) -> dict:
    """One whose Triage Workflow waits at a Gate, so that its Run is there to be seen."""
    repository = tmp_path / name
    git.make_repository(repository)
    project = make_project(client, repository, name, github_repo=repo)
    write_workflow(workflows, f"look-{name}", GATE.format(project=name))
    assert pick(client, project["id"], triage=f"look-{name}").status_code == 200
    return project


def issues(client: TestClient, github: FakeGitHub, project: dict, count: int) -> list[dict]:
    """The Tasks in Intake of this many new Issues, in the Issues' order."""
    for number in range(1, count + 1):
        github.open_issue(REPO, number, f"Issue {number}", f"Body {number}.")
    sync(client, project["id"])
    found = board(client, project["id"])["intake"]
    github.issue_reads.clear()
    return sorted(found, key=lambda task: task["issue_number"])


@pytest.fixture
def until(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Until:
    """Waits for something to show, looking each time pages are told of a change."""
    news = threading.Event()
    changes = client.app.state.changes
    publish = changes.publish

    def publishes() -> None:
        publish()
        news.set()

    monkeypatch.setattr(changes, "publish", publishes)

    def wait(holds: Callable[[], object]) -> None:
        deadline = monotonic() + 10
        while True:
            news.clear()
            if holds():
                return
            assert news.wait(max(0.0, deadline - monotonic())), "No page was told of it."

    return wait


def write_lock(database_file: Path):
    """Another connection that holds the database's write lock until it is committed."""
    connection = connect(database_file, isolation_level=None, check_same_thread=False)
    connection.execute("BEGIN IMMEDIATE")
    return closing(connection)


def card(client: TestClient, project: dict, task: dict) -> dict:
    """The Task's Card in Intake."""
    [found] = [t for t in board(client, project["id"])["intake"] if t["id"] == task["id"]]
    return found


def state_of(task: dict) -> tuple[str, str | None] | None:
    found = task["take_on"]
    return None if found is None else (found["state"], found["reason"])


TAKING_ON = ("taking_on", None)


def column(client: TestClient, task: dict) -> str:
    return read(client, task["id"])["column"]


def accepted(response) -> None:
    assert response.status_code == 202, response.text
    assert response.json() == {"take_on": along(None)}


def along(parent: dict | None) -> dict:
    """What a Task being taken on says, with the Parent Task it is taken along with."""
    number = None if parent is None else parent["number"]
    return {"state": "taking_on", "reason": None, "message": None, "with_number": number}


@pytest.mark.parametrize("triage", [True, False])
def test_the_press_is_answered_while_github_is_held_up(
    client: TestClient, github: FakeGitHub, linked: dict, until: Until, triage: bool
) -> None:
    [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    assert card(client, linked, task)["take_on"] is None
    hold = github.hold_issue_reads()

    accepted(press(client, task["id"], approved, triage=triage))

    assert state_of(card(client, linked, task)) == TAKING_ON
    assert state_of(read(client, task["id"])) == TAKING_ON
    assert len(board(client, linked["id"])["intake"]) == 1  # and so Intake's count
    hold.release()
    until(lambda: column(client, task) == "later")

    assert board(client, linked["id"])["intake"] == []
    assert read(client, task["id"])["take_on"] is None
    assert [r["state"] for r in runs_of(client, task["id"])] == (["at_gate"] if triage else [])


@pytest.mark.parametrize("triage", [True, False])
def test_the_press_is_answered_while_the_database_is_written_to(
    client: TestClient, local: dict, until: Until, database_file: Path, triage: bool
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]

    with write_lock(database_file) as other:
        accepted(press(client, task["id"], approved, triage=triage))
        assert state_of(card(client, local, task)) == TAKING_ON
        assert runs_of(client, task["id"]) == []
        other.execute("COMMIT")

    until(lambda: column(client, task) == "later")
    assert len(runs_of(client, task["id"])) == int(triage)


def test_another_task_moves_while_one_is_held_up_at_github(
    client: TestClient, github: FakeGitHub, linked: dict, until: Until
) -> None:
    [held] = issues(client, github, linked, 1)
    other = waiting(client, linked)
    approved = shown(client, held["id"])["approved"]
    hold = github.hold_issue_reads()
    accepted(press(client, held["id"], approved))

    accepted(press(client, other["id"]))

    until(lambda: column(client, other) == "later")
    assert state_of(card(client, linked, held)) == TAKING_ON
    hold.release()
    until(lambda: column(client, held) == "later")


def test_a_fifth_press_waits_for_a_place(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    git: FakeGit,
    linked: dict,
    until: Until,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tasks = issues(client, github, linked, 5)
    approved = [shown(client, task["id"])["approved"] for task in tasks]
    github.issue_reads.clear()
    holds = [github.hold_issue_reads(number) for number in range(1, 5)]
    for task, text in zip(tasks[:4], approved[:4], strict=True):
        accepted(press(client, task["id"], text))
    for hold in holds:
        assert hold.reached.wait(10)

    def asked(*_args, **_kwargs):
        raise AssertionError("The press asked tmux or git.")

    with monkeypatch.context() as patched:
        patched.setattr(session_host, "live_sessions", asked)
        for name in dir(git):
            if not name.startswith("_") and callable(getattr(git, name)):
                patched.setattr(git, name, asked)
        accepted(press(client, tasks[4]["id"], approved[4]))

    assert len(github.issue_reads) == 4  # the press asked GitHub nothing, and it has no place
    assert len([t for t in threading.enumerate() if t.name == "take-on"]) == 4
    assert state_of(card(client, linked, tasks[4])) == TAKING_ON

    holds[0].release()
    until(lambda: column(client, tasks[4]) == "later")

    assert [state_of(card(client, linked, t)) for t in tasks[1:4]] == [TAKING_ON] * 3
    for hold in holds[1:]:
        hold.release()
    until(lambda: board(client, linked["id"])["intake"] == [])


def test_a_second_press_is_refused_and_two_at_once_give_one_run(
    client: TestClient, local: dict, until: Until, database_file: Path
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    answers: list = []
    start = threading.Barrier(2, timeout=10)

    def pressing() -> None:
        start.wait()
        answers.append(press(client, task["id"], approved))

    with write_lock(database_file) as other:
        threads = [threading.Thread(target=pressing) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        third = press(client, task["id"], approved, triage=False)
        other.execute("COMMIT")

    assert sorted(a.status_code for a in answers) == [202, 409]
    for refused in [third, *(a for a in answers if a.status_code == 409)]:
        assert refused.json()["reason"] == "already_taking_on", refused.text
    until(lambda: column(client, task) == "later")
    assert len(runs_of(client, task["id"])) == 1


def changed_text(client, github, task, monkeypatch) -> None:
    github.edit_issue(REPO, 1, body="Something else.")


def closed(client, github, task, monkeypatch) -> None:
    github.close_issue(REPO, 1)


def unreadable(client, github, task, monkeypatch) -> None:
    github.failure = "GitHub did not answer within 30 s."


def crashes(client, github, task, monkeypatch) -> None:
    github.crashes[REPO] = RuntimeError("nobody expects this")


def archived(client, github, task, monkeypatch) -> None:
    assert client.post(f"/api/projects/{task['project_id']}/archive").is_success


def not_saved(client, github, task, monkeypatch) -> None:
    def fails(*_args, **_kwargs):
        raise RuntimeError("the Run could not begin")

    monkeypatch.setattr(client.app.state.runs, "_begin_next", fails)


def busy(client, github, task, monkeypatch) -> None:
    """Another connection keeps the write lock for longer than the Take on waits for it."""
    lock = taking_on.lock_out_other_changes

    def held(db) -> None:
        with write_lock(Path(db.get_bind().url.database)):
            db.connection().exec_driver_sql("PRAGMA busy_timeout = 20")
            try:
                lock(db)
            finally:
                db.connection().exec_driver_sql("PRAGMA busy_timeout = 15000")

    monkeypatch.setattr(taking_on, "lock_out_other_changes", held)
    monkeypatch.setattr(take_ons, "KEEP_TRYING_SECONDS", 0)


@pytest.mark.parametrize(
    ("happens", "reason"),
    [
        (changed_text, "issue_changed"),
        (closed, "issue_not_open"),
        (unreadable, "github_unreadable"),
        (crashes, "take_on_failed"),
        (not_saved, "take_on_failed"),
        (archived, "project_archived"),
        (busy, "database_busy"),
    ],
)
def test_what_stops_a_take_on_is_said_on_the_task(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    push_sender: FakePushSender,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    happens,
    reason: str,
) -> None:
    [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    subscription = {
        "endpoint": "https://push.example.net/send/one",
        "keys": {"p256dh": "p", "auth": "a"},
    }
    assert client.put("/api/web-push/subscriptions", json=subscription).is_success
    happens(client, github, task, monkeypatch)

    response = take_on(client, task["id"], approved)

    if reason == "project_archived":  # whose Tasks can't be read while it is
        assert client.post(f"/api/projects/{task['project_id']}/unarchive").is_success
    message = not_taken(client, response, task["id"], reason)
    assert message
    if reason == "take_on_failed":
        assert "could not take the Task on" in message and "Try again" in message
        assert f"Taking on T-{task['number']}" in caplog.text  # logged, with its error
        assert "RuntimeError" in caplog.text
    assert read(client, task["id"])["taken_on_at"] is None
    assert push_sender.sent == []
    assert client.get("/api/desk").json()["needs_you"] == []


def test_pressing_again_clears_the_old_reason(
    client: TestClient, local: dict, until: Until, database_file: Path
) -> None:
    task = waiting(client, local)
    old = shown(client, task["id"])["approved"]
    client.patch(f"/api/tasks/{task['id']}", json={"body": "and also this"})
    not_taken(client, take_on(client, task["id"], old), task["id"], "issue_changed")
    assert state_of(card(client, local, task)) == ("not_taken_on", "issue_changed")
    new = shown(client, task["id"])["approved"]

    with write_lock(database_file) as other:
        accepted(press(client, task["id"], new))
        assert state_of(card(client, local, task)) == TAKING_ON
        other.execute("COMMIT")

    until(lambda: column(client, task) == "later")


@pytest.mark.parametrize("kind", ["local", "linked"])
def test_a_note_added_after_the_text_was_read_stops_the_take_on(
    client: TestClient,
    github: FakeGitHub,
    local: dict,
    linked: dict,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    if kind == "local":
        task = waiting(client, local)
    else:
        [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    runs = client.app.state.runs
    check_merges = runs.check_merges

    def a_note_arrives(db, task_id: int) -> None:
        """Between the reading of a Linked Task's text and the write lock."""
        added = client.post(f"/api/tasks/{task_id}/notes", json={"text": "Wait."})
        assert added.status_code == 201, added.text
        check_merges(db, task_id)

    monkeypatch.setattr(runs, "check_merges", a_note_arrives)

    response = take_on(client, task["id"], approved)

    not_taken(client, response, task["id"], "issue_changed")


def test_a_page_that_read_the_task_before_it_moved_still_marks_it(
    client: TestClient,
    session_host: FakeSessionHost,
    local: dict,
    database_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    live_sessions = session_host.live_sessions

    with write_lock(database_file) as other:
        accepted(press(client, task["id"], approved, triage=False))
        moved: list = []

        def it_moves_meanwhile():
            """Between the Board's reading of Intake and its answer."""
            if not moved:
                moved.append(other.execute("COMMIT"))
                carried_out()
            return live_sessions()

        with monkeypatch.context() as patched:
            patched.setattr(session_host, "live_sessions", it_moves_meanwhile)
            found = card(client, local, task)

    assert moved and state_of(found) == TAKING_ON
    assert column(client, task) == "later"


def test_a_task_that_has_moved_says_nothing_while_the_take_on_still_ends(
    client: TestClient, local: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    moved, go_on = threading.Event(), threading.Event()

    def held() -> None:
        """Called once the move is saved."""
        moved.set()
        go_on.wait(10)

    monkeypatch.setattr(client.app.state.runs, "changed", held)
    accepted(press(client, task["id"], approved, triage=False))
    try:
        assert moved.wait(10)
        found = read(client, task["id"])
        assert (found["column"], found["take_on"]) == ("later", None)
    finally:
        go_on.set()
        carried_out()


def test_pages_are_told_when_a_take_on_fails(
    client: TestClient, github: FakeGitHub, linked: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    hold = github.hold_issue_reads()
    accepted(press(client, task["id"], approved))
    told = threading.Event()
    monkeypatch.setattr(client.app.state.changes, "publish", told.set)

    github.close_issue(REPO, 1)
    hold.release()

    assert told.wait(10)
    assert state_of(card(client, linked, task)) == ("not_taken_on", "issue_not_open")


def test_a_press_on_an_unknown_task_is_refused(client: TestClient) -> None:
    response = press(client, 999, {"title": "none"})

    assert (response.status_code, response.json()["reason"]) == (404, "task_not_found")


def test_a_press_without_the_approved_text_is_refused(client: TestClient, local: dict) -> None:
    task = waiting(client, local)

    response = client.post(f"/api/tasks/{task['id']}/take-on", json={})

    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "approval_required"
    assert read(client, task["id"])["take_on"] is None


def test_a_child_task_says_in_its_parents_list_that_it_is_being_taken_on(
    client: TestClient, local: dict, until: Until, database_file: Path
) -> None:
    parent = make_task(client, local["id"], "spec")
    child = waiting(client, local, "child")
    with_parent(client, child["id"], parent["id"])
    approved = shown(client, child["id"])["approved"]

    with write_lock(database_file) as other:
        accepted(press(client, child["id"], approved, triage=False))
        [listed] = read(client, parent["id"])["children"]
        assert state_of(listed) == TAKING_ON
        assert read(client, parent["id"])["take_on"] is None
        other.execute("COMMIT")

    until(lambda: column(client, child) == "later")
    [listed] = read(client, parent["id"])["children"]
    assert listed["take_on"] is None


def test_a_later_task_with_a_deleted_tasks_id_has_none_of_its_take_on(
    client: TestClient, local: dict
) -> None:
    task = waiting(client, local)
    old = shown(client, task["id"])["approved"]
    client.patch(f"/api/tasks/{task['id']}", json={"body": "and also this"})
    not_taken(client, take_on(client, task["id"], old), task["id"], "issue_changed")
    assert client.delete(f"/api/tasks/{task['id']}").is_success
    with Session(client.app.state.engine) as db:  # as a database restored from before may
        later = Task(
            id=task["id"],
            project_id=local["id"],
            number=99,
            title="new",
            column="intake",
            position=0,
        )
        db.add(later)
        db.commit()

    assert read(client, task["id"])["take_on"] is None


def test_a_task_taken_out_of_intake_before_its_turn_is_left_alone(
    client: TestClient, github: FakeGitHub, linked: dict, local: dict
) -> None:
    tasks = issues(client, github, linked, 4)
    approved = [shown(client, task["id"])["approved"] for task in tasks]
    hold = github.hold_issue_reads()
    for task, text in zip(tasks, approved, strict=True):
        accepted(press(client, task["id"], text))
    gone = waiting(client, local)
    accepted(press(client, gone["id"]))
    finished(client, gone)

    hold.release()
    for thread in [t for t in threading.enumerate() if t.name == "take-on"]:
        thread.join(20)

    left = read(client, gone["id"])
    assert (left["column"], left["take_on"]) == ("done", None)
    assert runs_of(client, gone["id"]) == []


def test_a_task_under_a_parent_in_intake_is_refused_at_once(
    client: TestClient, local: dict
) -> None:
    parent = waiting(client, local, "spec")
    child = waiting(client, local, "child")
    assert set_parent(client, child["id"], parent["id"]).status_code == 200

    response = press(client, child["id"], {"title": "child"})

    assert (response.status_code, response.json()["reason"]) == (409, "task_in_intake")
    assert read(client, child["id"])["take_on"] is None


# --- The Tasks and presses a Take on meets -------------------------------------------------


def below(client: TestClient, project: dict, parent: dict, title: str = "child") -> dict:
    """A new Child Task in Intake under this Task."""
    child = waiting(client, project, title)
    assert set_parent(client, child["id"], parent["id"]).status_code == 200
    return read(client, child["id"])


def listed(client: TestClient, parent: dict, child: dict) -> dict:
    """The Child Task as its Parent Task's list has it."""
    [found] = [c for c in read(client, parent["id"])["children"] if c["id"] == child["id"]]
    return found


def held_before_the_move(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Hold:
    """Keeps every Take on waiting after its first look at the Task, with the database free."""
    hold = Hold()
    runs = client.app.state.runs
    check_merges = runs.check_merges

    def waits(db, task_id: int) -> None:
        hold.wait()
        check_merges(db, task_id)

    monkeypatch.setattr(runs, "check_merges", waits)
    return hold


def all_runs(client: TestClient) -> list[Run]:
    with Session(client.app.state.engine) as db:
        return list(db.exec(select(Run)))


def finished(client: TestClient, task: dict) -> None:
    response = client.post(f"/api/tasks/{task['id']}/finish", json={})
    assert response.is_success, response.text


def reopened_on_github(client: TestClient, github: FakeGitHub, project: dict) -> None:
    """Issue 1 is closed and opened again, and Sync sees both."""
    github.close_issue(REPO, 1)
    sync(client, project["id"])
    github.reopen_issue(REPO, 1)
    sync(client, project["id"])


def test_the_child_tasks_of_a_parent_being_taken_on_say_so_and_move_with_it(
    client: TestClient, local: dict, until: Until, database_file: Path
) -> None:
    parent = waiting(client, local, "spec")
    child = below(client, local, parent)
    grandchild = below(client, local, child, "grandchild")
    approved = shown(client, parent["id"])["approved"]

    with write_lock(database_file) as other:
        accepted(press(client, parent["id"], approved))

        assert read(client, parent["id"])["take_on"] == along(None)
        assert read(client, child["id"])["take_on"] == along(parent)
        assert read(client, grandchild["id"])["take_on"] == along(parent)
        assert listed(client, parent, child)["take_on"] == along(parent)
        assert listed(client, child, grandchild)["take_on"] == along(parent)
        other.execute("COMMIT")

    until(lambda: column(client, parent) == "later")
    for one in (child, grandchild):
        found = read(client, one["id"])
        assert (found["column"], found["take_on"]) == ("later", None)
    assert listed(client, parent, child)["take_on"] is None


def test_a_parents_failed_take_on_is_said_on_it_and_unmarks_its_child_tasks(
    client: TestClient, github: FakeGitHub, linked: dict, until: Until
) -> None:
    [parent] = issues(client, github, linked, 1)
    child = waiting(client, linked, "child")
    old = shown(client, child["id"])["approved"]
    client.patch(f"/api/tasks/{child['id']}", json={"body": "and also this"})
    not_taken(client, take_on(client, child["id"], old), child["id"], "issue_changed")
    assert set_parent(client, child["id"], parent["id"]).status_code == 200
    grandchild = below(client, linked, child, "grandchild")
    approved = shown(client, parent["id"])["approved"]
    hold = github.hold_issue_reads()
    accepted(press(client, parent["id"], approved))
    assert read(client, child["id"])["take_on"] == along(parent)

    github.close_issue(REPO, 1)
    hold.release()
    carried_out()

    assert state_of(card(client, linked, parent)) == ("not_taken_on", "issue_not_open")
    assert read(client, child["id"])["take_on"] is None  # its own old reason included
    assert read(client, grandchild["id"])["take_on"] is None
    assert listed(client, parent, child)["take_on"] is None


def test_turn_down_is_refused_for_a_task_being_taken_on_or_along(
    client: TestClient, github: FakeGitHub, linked: dict
) -> None:
    [parent] = issues(client, github, linked, 1)
    child = below(client, linked, parent)
    grandchild = below(client, linked, child, "grandchild")
    approved = shown(client, parent["id"])["approved"]
    hold = github.hold_issue_reads()
    accepted(press(client, parent["id"], approved))

    for task in (parent, child, grandchild):
        response = turn_down(client, task["id"], children="wontfix")
        assert (response.status_code, response.json()["reason"]) == (409, "already_taking_on")
        assert f"T-{task['number']}" in response.json()["message"]
        found = read(client, task["id"])
        assert (found["column"], found["labels"]) == ("intake", [])

    hold.release()
    carried_out()
    assert [column(client, t) for t in (parent, child, grandchild)] == ["later"] * 3


@pytest.mark.parametrize("attempt", range(5))
def test_turn_down_and_take_on_at_once_end_in_one_of_the_two(
    client: TestClient, local: dict, attempt: int
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    answers: dict = {}
    start = threading.Barrier(2, timeout=10)

    def pressing(name: str, do: Callable) -> None:
        start.wait()
        answers[name] = do()

    threads = [
        threading.Thread(target=pressing, args=("on", lambda: press(client, task["id"], approved))),
        threading.Thread(target=pressing, args=("down", lambda: turn_down(client, task["id"]))),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    carried_out()

    found = read(client, task["id"])
    labels = [label["name"] for label in found["labels"]]
    ended = (found["column"], labels, len(all_runs(client)), answers["down"].status_code)
    assert ended in [("done", ["wontfix"], 0, 200), ("later", [], 1, 409)], ended
    assert found["take_on"] is None


def test_a_take_on_pressed_while_a_turn_down_is_saved_does_nothing(
    client: TestClient, local: dict, database_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    turning_down = finishing.turn_down
    answers: list = []

    def pressed_meanwhile(*args, **kwargs):
        """Between the Turn down's look at the Take ons and its move."""
        with (  # no Take on can move it now
            closing(connect(database_file, timeout=0)) as other,
            pytest.raises(OperationalError, match="locked"),
        ):
            other.execute("BEGIN IMMEDIATE")
        thread = threading.Thread(
            target=lambda: answers.append(press(client, task["id"], approved))
        )
        thread.start()
        thread.join(10)
        return turning_down(*args, **kwargs)

    monkeypatch.setattr(finishing, "turn_down", pressed_meanwhile)

    assert turn_down(client, task["id"]).status_code == 200
    carried_out()
    [answer] = answers
    accepted(answer)

    found = read(client, task["id"])
    assert (found["column"], found["take_on"]) == ("done", None)
    assert all_runs(client) == []


@pytest.mark.parametrize("happens", ["delete", "finish"])
@pytest.mark.parametrize("kind", ["local", "linked"])
def test_a_task_deleted_dismissed_or_finished_meanwhile_has_no_mark_reason_or_run(
    client: TestClient,
    github: FakeGitHub,
    local: dict,
    linked: dict,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    happens: str,
) -> None:
    if kind == "local":
        task = waiting(client, local)
    else:
        [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    hold = held_before_the_move(client, monkeypatch)
    accepted(press(client, task["id"], approved))
    assert hold.reached.wait(10)

    if happens == "delete":  # which Dismisses a Linked Task's Issue
        assert client.delete(f"/api/tasks/{task['id']}").is_success
    else:
        finished(client, task)
        assert read(client, task["id"])["take_on"] is None
    hold.release()
    carried_out()

    if happens == "delete":
        assert client.get(f"/api/tasks/{task['id']}").status_code == 404
    else:
        found = read(client, task["id"])
        assert (found["column"], found["take_on"]) == ("done", None)
    assert all_runs(client) == []


def test_a_reason_for_a_task_finished_meanwhile_does_not_come_back_with_it(
    client: TestClient, github: FakeGitHub, linked: dict
) -> None:
    [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    hold = github.hold_issue_reads()
    accepted(press(client, task["id"], approved))
    assert hold.reached.wait(10)

    finished(client, task)
    github.edit_issue(REPO, 1, body="Something else.")  # which the held read then finds
    hold.release()
    carried_out()
    reopened_on_github(client, github, linked)

    found = read(client, task["id"])
    assert (found["column"], found["take_on"]) == ("intake", None)


@pytest.mark.parametrize("again", [False, True], ids=["left", "pressed-again"])
def test_a_take_on_leaves_alone_a_task_that_was_finished_and_came_back(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,
    monkeypatch: pytest.MonkeyPatch,
    again: bool,
) -> None:
    [task] = issues(client, github, linked, 1)
    approved = shown(client, task["id"])["approved"]
    hold = held_before_the_move(client, monkeypatch)
    accepted(press(client, task["id"], approved))
    assert hold.reached.wait(10)
    finished(client, task)
    reopened_on_github(client, github, linked)
    found = read(client, task["id"])
    assert (found["column"], found["take_on"]) == ("intake", None)

    if again:  # the old press is not in its way
        accepted(press(client, task["id"], approved))
    hold.release()
    carried_out()

    found = read(client, task["id"])
    assert (found["column"], found["take_on"]) == ("later" if again else "intake", None)
    assert len(all_runs(client)) == int(again)


def test_a_child_task_finished_or_deleted_meanwhile_is_left_out(
    client: TestClient, github: FakeGitHub, linked: dict
) -> None:
    [parent] = issues(client, github, linked, 1)
    done, gone, kept = (below(client, linked, parent, name) for name in ("done", "gone", "kept"))
    approved = shown(client, parent["id"])["approved"]
    hold = github.hold_issue_reads()
    accepted(press(client, parent["id"], approved))

    finished(client, done)
    assert client.delete(f"/api/tasks/{gone['id']}").is_success
    assert read(client, done["id"])["take_on"] is None
    assert listed(client, parent, done)["take_on"] is None
    assert listed(client, parent, kept)["take_on"] == along(parent)
    hold.release()
    carried_out()

    assert [column(client, t) for t in (parent, done, kept)] == ["later", "done", "later"]
    assert all_runs(client) == []


def test_a_parent_whose_only_child_task_is_deleted_meanwhile_still_begins_nothing(
    client: TestClient, github: FakeGitHub, linked: dict
) -> None:
    [parent] = issues(client, github, linked, 1)
    child = below(client, linked, parent)
    sheet = shown(client, parent["id"])
    assert sheet["workflow_id"] is None  # what the press was told
    hold = github.hold_issue_reads()
    accepted(press(client, parent["id"], sheet["approved"]))

    assert client.delete(f"/api/tasks/{child['id']}").is_success
    hold.release()
    carried_out()

    assert column(client, parent) == "later"
    assert all_runs(client) == []


def test_a_local_task_edited_just_before_it_would_move_is_not_taken_on(
    client: TestClient, local: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = waiting(client, local)
    approved = shown(client, task["id"])["approved"]
    hold = Hold()
    lock = taking_on.lock_out_other_changes

    def waits(db) -> None:
        hold.wait()
        lock(db)

    monkeypatch.setattr(taking_on, "lock_out_other_changes", waits)
    accepted(press(client, task["id"], approved, triage=False))
    assert hold.reached.wait(10)

    assert client.patch(f"/api/tasks/{task['id']}", json={"body": "Something else."}).is_success
    hold.release()
    carried_out()

    assert state_of(card(client, local, task)) == ("not_taken_on", "issue_changed")
    assert all_runs(client) == []


def test_turning_down_a_task_with_a_reason_clears_it_for_good(
    client: TestClient, github: FakeGitHub, linked: dict
) -> None:
    [task] = issues(client, github, linked, 1)
    old = shown(client, task["id"])["approved"]
    github.edit_issue(REPO, 1, body="Something else.")
    not_taken(client, take_on(client, task["id"], old), task["id"], "issue_changed")

    response = turn_down(client, task["id"])

    assert response.status_code == 200, response.text
    assert response.json()["take_on"] is None
    reopened_on_github(client, github, linked)
    found = read(client, task["id"])
    assert (found["column"], found["take_on"]) == ("intake", None)
