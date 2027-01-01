"""The text of a Linked Task in Intake is kept in memory as last read (ADR-0082): the page's
reading is answered from it and says so, and a check or a Take on reads GitHub again.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_intake import set_parent, waiting
from test_projects import make_project
from test_sync import REPO, sync
from test_take_on import carried_out, not_taken, press, shown, taken
from test_take_on_reading import forget, linked, project, refusal  # noqa: F401  (fixtures)
from test_tasks import board

OTHER_REPO = "acme/gadgets"


def reading(client: TestClient, task_id: int, check: bool = False):
    query = "?check=true" if check else ""
    return client.get(f"/api/tasks/{task_id}/take-on{query}")


def checked(client: TestClient, task_id: int) -> dict:
    response = reading(client, task_id, check=True)
    assert response.status_code == 200, response.text
    return response.json()


class Asked:
    """A request made in a thread of its own, answered within a time limit or not at all."""

    def __init__(self, client: TestClient, task_id: int, check: bool = False) -> None:
        self._answers: list = []
        self._thread = threading.Thread(
            target=lambda: self._answers.append(reading(client, task_id, check)), daemon=True
        )
        self._thread.start()

    def waits(self) -> bool:
        self._thread.join(1)
        return self._thread.is_alive()

    def answer(self):
        self._thread.join(10)
        assert not self._thread.is_alive(), "The request was not answered."
        [response] = self._answers
        return response


@contextmanager
def held_up(github: FakeGitHub, number: int = 2) -> Iterator:
    """GitHub does not answer for this Issue while the context lasts."""
    hold = github.hold_issue_reads(number)
    try:
        yield hold
    finally:
        hold.release()


def from_memory(client: TestClient, github: FakeGitHub, task_id: int) -> dict:
    """The reading as it is answered while GitHub is held up."""
    with held_up(github):
        response = Asked(client, task_id).answer()
    assert response.status_code == 200, response.text
    assert response.json()["kept"] is True
    return response.json()


def test_the_second_opening_is_answered_while_github_is_held_up(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    github.comment(REPO, 2, "Spam.", hidden=True)
    first = shown(client, linked["id"])
    assert first["kept"] is False
    forget(github)

    second = from_memory(client, github, linked["id"])

    assert second == {**first, "kept": True}
    assert second["comments"]["hidden_count"] == 1
    assert (github.issue_reads, github.comment_reads) == ([], [])


@pytest.mark.parametrize(
    ("change", "newer"),
    [
        (
            lambda github: github.edit_issue(REPO, 2, body="Do that."),
            lambda sheet: sheet["approved"]["body"] == "Do that.",
        ),
        (
            lambda github: github.comment(REPO, 2, "Also that."),
            lambda sheet: (
                sheet["approved"]["comments"][-1]["text"] == "Also that."
                and sheet["comments"]["comments"][-1]["text"] == "Also that."
            ),
        ),
    ],
    ids=["issue", "comment"],
)
def test_a_check_finds_newer_text_which_the_next_reading_has(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
    change,
    newer,
) -> None:
    shown(client, linked["id"])
    change(github)

    found = checked(client, linked["id"])

    assert found["kept"] is False and newer(found)
    assert newer(from_memory(client, github, linked["id"]))


def test_a_check_that_fails_leaves_the_kept_text_in_place(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    first = shown(client, linked["id"])
    github.failure = "GitHub did not answer within 30 s."

    refusal(reading(client, linked["id"], check=True), 502, "github_unreadable")

    assert from_memory(client, github, linked["id"]) == {**first, "kept": True}


def test_an_issue_found_closed_keeps_no_text(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    shown(client, linked["id"])
    github.close_issue(REPO, 2)

    refusal(reading(client, linked["id"], check=True), 409, "issue_not_open")

    refusal(reading(client, linked["id"]), 409, "issue_not_open")


def test_a_note_added_since_is_in_the_text_to_approve(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    shown(client, linked["id"])
    added = client.post(f"/api/tasks/{linked['id']}/notes", json={"text": "Mind the step."})
    assert added.status_code == 201, added.text

    sheet = from_memory(client, github, linked["id"])

    assert [note["text"] for note in sheet["approved"]["notes"]] == ["Mind the step."]


def left_and_came_back(client: TestClient, github: FakeGitHub, own: dict) -> None:
    """Issue #2 closed, which finishes its Task, and reopened, which brings it back to Intake."""
    github.close_issue(REPO, 2)
    sync(client, own["id"])
    github.reopen_issue(REPO, 2)
    github.edit_issue(REPO, 2, body="Reopened.")
    sync(client, own["id"])
    assert 2 in [task["issue_number"] for task in board(client, own["id"])["intake"]]


def test_a_task_that_left_intake_and_came_back_does_not_get_the_old_text(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
    project: dict,  # noqa: F811
) -> None:
    shown(client, linked["id"])

    left_and_came_back(client, github, project)

    sheet = shown(client, linked["id"])
    assert (sheet["kept"], sheet["approved"]["body"]) == (False, "Reopened.")


def turn_down(client: TestClient, task_id: int) -> None:
    response = client.post(f"/api/tasks/{task_id}/turn-down", json={})
    assert response.status_code == 200, response.text


def test_a_read_under_way_as_the_task_leaves_does_not_put_its_text_back(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
    project: dict,  # noqa: F811
) -> None:
    with held_up(github) as hold:
        opening = Asked(client, linked["id"])
        assert hold.reached.wait(10)
        turn_down(client, linked["id"])
    opening.answer()

    left_and_came_back(client, github, project)

    sheet = shown(client, linked["id"])
    assert (sheet["kept"], sheet["approved"]["body"]) == (False, "Reopened.")


def test_a_task_put_under_a_parent_task_in_intake_keeps_no_text(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
    project: dict,  # noqa: F811
) -> None:
    shown(client, linked["id"])
    parent = waiting(client, project)
    assert set_parent(client, linked["id"], parent["id"]).status_code == 200
    github.edit_issue(REPO, 2, body="Edited meanwhile.")
    assert set_parent(client, linked["id"], None).status_code == 200

    sheet = shown(client, linked["id"])

    assert (sheet["kept"], sheet["approved"]["body"]) == (False, "Edited meanwhile.")


def change_repo(client: TestClient, own: dict, repo: str) -> None:
    response = client.patch(f"/api/projects/{own['id']}", json={"github_repo": repo})
    assert response.status_code == 200, response.text


def link(client: TestClient, task_id: int, number: int) -> None:
    response = client.post(f"/api/tasks/{task_id}/link", json={"issue_number": number})
    assert response.status_code == 200, response.text


def test_a_project_whose_repo_changed_does_not_get_the_old_repos_text(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
    project: dict,  # noqa: F811
) -> None:
    shown(client, linked["id"])
    github.open_issue(OTHER_REPO, 2, "A gadget", "Fix the gadget.")

    change_repo(client, project, OTHER_REPO)
    sync(client, project["id"])

    # The Task is Local now, and the new repo's #2 has a Task of its own.
    assert shown(client, linked["id"])["comments"] is None
    [found] = [t for t in board(client, project["id"])["intake"] if t["issue_number"] == 2]
    sheet = shown(client, found["id"])
    assert (sheet["kept"], sheet["approved"]["body"]) == (False, "Fix the gadget.")


def test_a_task_linked_to_another_issue_does_not_get_the_old_issues_text(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
    project: dict,  # noqa: F811
) -> None:
    shown(client, linked["id"])
    github.add_repo(OTHER_REPO)
    change_repo(client, project, OTHER_REPO)  # which unlinks it
    change_repo(client, project, REPO)
    github.edit_issue(REPO, 2, body="Edited meanwhile.")

    link(client, linked["id"], 3)
    sheet = shown(client, linked["id"])
    assert (sheet["kept"], sheet["approved"]["body"]) == (False, "Body 3.")

    change_repo(client, project, OTHER_REPO)
    change_repo(client, project, REPO)
    link(client, linked["id"], 2)
    sheet = shown(client, linked["id"])
    assert (sheet["kept"], sheet["approved"]["body"]) == (False, "Edited meanwhile.")


def test_a_take_on_compares_with_github_and_its_newer_text_is_shown_at_once(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    approved = shown(client, linked["id"])["approved"]
    github.comment(REPO, 2, "Also that.")
    forget(github)

    response = press(client, linked["id"], approved)
    carried_out()

    not_taken(client, response, linked["id"], "issue_changed")
    assert (github.issue_reads, github.comment_reads) == ([(REPO, 2)], [(REPO, 2)])
    sheet = from_memory(client, github, linked["id"])
    assert sheet["approved"]["comments"][-1]["text"] == "Also that."
    taken(client, linked["id"], approved=sheet["approved"])


def test_a_take_on_reads_github_for_itself_while_a_check_is_under_way(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    """And the check, which GitHub answered before the change, does not put the old text back."""
    approved = shown(client, linked["id"])["approved"]
    reached, released = threading.Event(), threading.Event()

    def answer_late() -> None:
        reached.set()
        assert released.wait(10)

    github.during_fetch = answer_late  # after the Issue is looked up, before it is answered
    checking = Asked(client, linked["id"], check=True)
    try:
        assert reached.wait(10)
        github.edit_issue(REPO, 2, body="Do that.")
        response = press(client, linked["id"], approved)
        carried_out()
        not_taken(client, response, linked["id"], "issue_changed")
        # Nor is the older read waited for by a check made from now on.
        later = Asked(client, linked["id"], check=True).answer()
        assert later.json()["approved"]["body"] == "Do that."
    finally:
        released.set()
    assert checking.answer().json()["approved"]["body"] == "Body 2."

    assert from_memory(client, github, linked["id"])["approved"]["body"] == "Do that."


def test_two_requests_at_once_read_github_once(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    with held_up(github) as hold:
        first = Asked(client, linked["id"])
        assert hold.reached.wait(10)
        second = Asked(client, linked["id"])
        assert second.waits()

    assert first.answer().json() == second.answer().json()
    assert (github.issue_reads, github.comment_reads) == ([(REPO, 2)], [(REPO, 2)])


def test_a_shared_read_that_fails_tells_both_and_the_next_request_tries_again(
    client: TestClient,
    github: FakeGitHub,
    linked: dict,  # noqa: F811
) -> None:
    with held_up(github) as hold:
        first = Asked(client, linked["id"])
        assert hold.reached.wait(10)
        second = Asked(client, linked["id"])
        assert second.waits()
        github.failure = "GitHub did not answer within 30 s."

    for response in (first.answer(), second.answer()):
        refusal(response, 502, "github_unreadable")
    assert github.issue_reads == [(REPO, 2)]

    github.failure = None
    assert shown(client, linked["id"])["kept"] is False
    assert github.issue_reads == [(REPO, 2)] * 2


@pytest.mark.parametrize("repo", [REPO, None], ids=["with a repo", "without one"])
def test_a_local_task_has_nothing_kept_and_asks_github_nothing(
    client: TestClient, github: FakeGitHub, git: FakeGit, tmp_path: Path, repo: str | None
) -> None:
    repository = tmp_path / "ledger"
    git.make_repository(repository)
    ledger = make_project(client, repository, "ledger", github_repo=repo)
    task = waiting(client, ledger)
    forget(github)

    for check in (False, False, True):
        assert reading(client, task["id"], check).json()["kept"] is False

    assert (github.issue_reads, github.comment_reads, github.snapshot_reads) == ([], [], [])
