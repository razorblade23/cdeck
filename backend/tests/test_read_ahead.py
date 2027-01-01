"""Reading ahead (ADR-0082): as Intake is opened, the texts of its Linked Tasks are read in the
background into what is kept, so that the first opening of one doesn't wait for GitHub.
"""

import logging
import threading
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_intake import set_parent, waiting
from test_projects import make_project
from test_sync import REPO, sync
from test_take_on import carried_out, press, read, shown, taken
from test_take_on_kept import Asked, from_memory, held_up, left_and_came_back, turn_down
from test_take_on_reading import forget, project  # noqa: F401  (fixture)
from test_tasks import board

from cdeck.github import GitHubError

# How many Issues reading ahead reads at once, as `docs/board.md` says.
AT_ONCE = 3
ISSUES = (1, 2, 3, 4, 5)


@pytest.fixture
def intake(client: TestClient, github: FakeGitHub, project: dict) -> dict[int, int]:  # noqa: F811
    """Five Linked Tasks in Intake, their ids by Issue number in the order of their Cards. Nothing
    is counted as read yet.
    """
    for number in ISSUES:
        github.open_issue(REPO, number, f"Issue {number}", f"Body {number}.")
    sync(client, project["id"])
    forget(github)
    return {t["issue_number"]: t["id"] for t in board(client, project["id"])["intake"]}


def ask(client: TestClient, project_id: int) -> None:
    """Ask to read ahead, which is answered at once."""
    response = client.post(f"/api/projects/{project_id}/intake/read-ahead")
    assert response.status_code == 204, response.text


def read_ahead_ended() -> None:
    for thread in [t for t in threading.enumerate() if t.name == "read-ahead"]:
        thread.join(10)
        assert not thread.is_alive(), "Reading ahead did not end."


def read_ahead(client: TestClient, project_id: int) -> None:
    ask(client, project_id)
    read_ahead_ended()


def numbers_read(github: FakeGitHub) -> list[int]:
    return sorted(number for _, number in github.issue_reads)


def test_the_first_opening_is_then_answered_while_github_is_held_up(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    github.comment(REPO, 2, "Me too.", author="hubot")

    read_ahead(client, project["id"])

    sheet = from_memory(client, github, intake[2])
    assert sheet["approved"]["body"] == "Body 2."
    assert [c["text"] for c in sheet["comments"]["comments"]] == ["Me too."]
    assert numbers_read(github) == list(ISSUES)


def test_it_is_answered_while_github_is_held_up_and_only_a_few_reads_are_under_way(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    holds = [github.hold_issue_reads(number) for number in intake]
    try:
        ask(client, project["id"])

        assert all(hold.reached.wait(10) for hold in holds[:AT_ONCE])
        assert not holds[AT_ONCE].reached.wait(0.5)
        assert len(github.issue_reads) == AT_ONCE
    finally:
        for hold in holds:
            hold.release()
    read_ahead_ended()
    assert numbers_read(github) == list(ISSUES)


def test_each_issue_is_read_once_when_asked_twice_and_a_task_is_opened_meanwhile(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    first = next(iter(intake))
    with held_up(github, number=None) as hold:
        ask(client, project["id"])
        assert hold.reached.wait(10)
        ask(client, project["id"])
        opening = Asked(client, intake[first])
        assert opening.waits()

    assert opening.answer().json()["approved"]["body"] == f"Body {first}."
    read_ahead_ended()
    assert numbers_read(github) == list(ISSUES)


def test_a_task_opened_before_its_turn_is_not_read_again(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    *ahead, _, last = intake
    holds = [github.hold_issue_reads(number) for number in ahead]
    try:
        ask(client, project["id"])
        assert all(hold.reached.wait(10) for hold in holds)
        shown(client, intake[last])  # while it still waits for a place
    finally:
        for hold in holds:
            hold.release()
    read_ahead_ended()

    assert numbers_read(github) == list(ISSUES)


def test_kept_texts_child_tasks_without_a_card_and_tasks_outside_intake_are_skipped(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    shown(client, intake[1])  # kept
    assert set_parent(client, intake[3], intake[2]).status_code == 200  # no Card of its own
    taken(client, intake[4], triage=False)  # now in Later, and keeps no text
    assert read(client, intake[4])["column"] == "later"
    waiting(client, project, "a Local Task")
    forget(github)

    read_ahead(client, project["id"])

    assert numbers_read(github) == [2, 5]
    assert (len(github.comment_reads), github.snapshot_reads) == (2, [])


def test_a_take_on_runs_while_reading_ahead_is_held_up(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    *others, last = intake
    approved = shown(client, intake[last])["approved"]
    # All the others, which is as many as there are places for Take ons.
    holds = [github.hold_issue_reads(number) for number in others]
    try:
        ask(client, project["id"])
        assert all(hold.reached.wait(10) for hold in holds[:AT_ONCE])

        assert press(client, intake[last], approved, triage=False).status_code == 202
        carried_out()

        assert read(client, intake[last])["column"] == "later"
    finally:
        for hold in holds:
            hold.release()
    read_ahead_ended()


def test_a_failed_read_is_logged_and_the_others_go_on(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # As many as are read at once, so that the rest is read only if their readers go on.
    unreadable, crashing, closed, *rest = intake
    errors = {unreadable: GitHubError("No answer."), crashing: RuntimeError("Broken.")}
    real = github.issue

    def issue(repo: str, number: int):
        if number in errors:
            raise errors[number]
        return real(repo, number)

    monkeypatch.setattr(github, "issue", issue)
    github.close_issue(REPO, closed)

    with caplog.at_level(logging.WARNING, logger="cdeck"):
        read_ahead(client, project["id"])

    logged = [r.getMessage() for r in caplog.records if r.name.endswith("read_ahead")]
    assert len(logged) == 3, logged
    assert any("No answer." in message for message in logged)
    for number in rest:
        from_memory(client, github, intake[number])

    monkeypatch.setattr(github, "issue", real)
    forget(github)
    assert shown(client, intake[unreadable])["kept"] is False
    assert numbers_read(github) == [unreadable]


def test_a_task_that_leaves_intake_during_its_read_keeps_no_text(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    with held_up(github, 2) as hold:
        ask(client, project["id"])
        assert hold.reached.wait(10)
        turn_down(client, intake[2])
    read_ahead_ended()

    left_and_came_back(client, github, project)

    sheet = shown(client, intake[2])
    assert (sheet["kept"], sheet["approved"]["body"]) == (False, "Reopened.")


def test_a_task_that_leaves_intake_before_its_turn_is_not_read(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    *ahead, _, last = intake
    holds = [github.hold_issue_reads(number) for number in ahead]
    try:
        ask(client, project["id"])
        assert all(hold.reached.wait(10) for hold in holds)
        turn_down(client, intake[last])
    finally:
        for hold in holds:
            hold.release()
    read_ahead_ended()

    assert numbers_read(github) == sorted(set(ISSUES) - {last})


def test_reading_ahead_ends_with_the_app_and_does_not_delay_the_stop(
    client: TestClient,
    github: FakeGitHub,
    project: dict,  # noqa: F811
    intake: dict[int, int],
) -> None:
    with held_up(github, number=None) as hold:
        ask(client, project["id"])
        assert hold.reached.wait(10)
        stop = threading.Thread(target=client.__exit__, args=(None, None, None), daemon=True)
        stop.start()
        stop.join(10)
        assert not stop.is_alive(), "The app waited for reading ahead to stop."
    read_ahead_ended()

    assert len(github.issue_reads) <= AT_ONCE


def test_no_live_update_is_sent(
    client: TestClient,
    project: dict,  # noqa: F811
    intake: dict[int, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    published: list[None] = []
    monkeypatch.setattr(client.app.state.changes, "publish", lambda: published.append(None))

    read_ahead(client, project["id"])

    assert published == []


def test_an_agent_may_not_ask(client: TestClient, project: dict) -> None:  # noqa: F811
    response = client.post(
        f"/api/projects/{project['id']}/intake/read-ahead",
        headers={"X-Cdeck-Author": "agent"},
    )

    assert response.status_code == 403, response.text


def test_a_project_without_a_repo_asks_github_nothing(
    client: TestClient, github: FakeGitHub, git: FakeGit, tmp_path: Path
) -> None:
    repository = tmp_path / "ledger"
    git.make_repository(repository)
    ledger = make_project(client, repository, "ledger")
    waiting(client, ledger)
    forget(github)

    read_ahead(client, ledger["id"])

    assert (github.issue_reads, github.comment_reads, github.snapshot_reads) == ([], [], [])
