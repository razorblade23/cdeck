"""An Issue's sub-issue and blocked-by links are copied onto its Task once per link (ADR-0036)."""

import logging

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved
from intake_helpers import sync_and_take_on
from sqlmodel import Session, select
from test_blockers import block, unblock
from test_child_tasks import set_parent
from test_sync import REPO, sync
from test_tasks import board

from cdeck.board.models import Task
from cdeck.board.pending_links import PendingLink


def open_issues(github: FakeGitHub, *numbers: int) -> None:
    for number in numbers:
        github.open_issue(REPO, number, f"issue {number}")


def task_id(client: TestClient, number: int) -> int:
    with Session(client.app.state.engine) as session:
        return session.exec(select(Task.id).where(Task.issue_number == number)).one()


def read(client: TestClient, number: int) -> dict:
    return client.get(f"/api/tasks/{task_id(client, number)}").json()


def parent_number(client: TestClient, number: int) -> int | None:
    shown = read(client, number)
    if shown["parent_id"] is None:
        return None
    return client.get(f"/api/tasks/{shown['parent_id']}").json()["issue_number"]


def blocker_numbers(client: TestClient, number: int) -> list[int]:
    ids = [b["id"] for b in read(client, number)["blocked_by"]]
    return [client.get(f"/api/tasks/{i}").json()["issue_number"] for i in ids]


def forget_that_links_were_read(client: TestClient) -> None:
    """As the Tasks are left by a version from before the copy."""
    with Session(client.app.state.engine) as session:
        for task in session.exec(select(Task)):
            task.links_read = False
            session.add(task)
        session.commit()


def pending(client: TestClient) -> list[tuple[int, str, int]]:
    with Session(client.app.state.engine) as session:
        rows = session.exec(select(PendingLink)).all()
        return [(x.task_id, x.kind, x.other_issue_number) for x in rows]


def test_a_sub_issue_link_makes_a_child_task_and_a_blocked_by_link_a_blocker(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2, 3)
    github.link_sub_issue(REPO, 1, 2)
    github.link_blocker(REPO, 3, 2)

    sync_and_take_on(client, project["id"])

    assert parent_number(client, 2) == 1
    assert blocker_numbers(client, 3) == [2]
    assert read(client, 3)["blocked"] is True
    assert [t["issue_number"] for t in board(client, project["id"])["later"]] == [1, 3]


def test_a_child_task_loses_its_card_unless_it_is_in_now(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2, 3)
    sync_and_take_on(client, project["id"])
    moved(client, task_id(client, 2), "next")
    moved(client, task_id(client, 3), "now")
    github.link_sub_issue(REPO, 1, 2)
    github.link_sub_issue(REPO, 1, 3)

    forget_that_links_were_read(client)
    sync_and_take_on(client, project["id"])

    shown = board(client, project["id"])
    assert [t["issue_number"] for t in shown["later"]] == [1]
    assert shown["next"] == []
    assert [t["issue_number"] for t in shown["now"]] == [3]
    assert read(client, 2)["column"] == "later"


def test_an_open_task_is_not_put_under_a_parent_that_is_in_done(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2)
    sync_and_take_on(client, project["id"])
    github.close_issue(REPO, 1)
    sync_and_take_on(client, project["id"])
    moved(client, task_id(client, 2), "next")
    github.link_sub_issue(REPO, 1, 2)

    forget_that_links_were_read(client)
    sync_and_take_on(client, project["id"])

    assert read(client, 1)["column"] == "done"
    assert (read(client, 2)["parent_id"], read(client, 2)["column"]) == (None, "next")
    assert [t["issue_number"] for t in board(client, project["id"])["next"]] == [2]


def test_a_link_waits_for_the_other_issue_to_have_a_task_and_costs_no_read_meanwhile(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 2)
    github.link_sub_issue(REPO, 1, 2)
    github.link_blocker(REPO, 2, 3)

    sync(client, project["id"])
    assert parent_number(client, 2) is None and blocker_numbers(client, 2) == []
    assert len(pending(client)) == 2

    open_issues(github, 1)
    github.link_blocker(REPO, 5, 1)  # added later, on an Issue not yet on the board
    sync(client, project["id"])
    assert parent_number(client, 2) == 1
    assert blocker_numbers(client, 2) == []
    assert [kind for _, kind, _ in pending(client)] == ["blocker"]

    open_issues(github, 3)
    sync(client, project["id"])
    assert blocker_numbers(client, 2) == [3]
    assert pending(client) == []
    assert github.link_reads == [(REPO, (2,)), (REPO, (1,)), (REPO, (3,))]  # new Issues only


def test_links_added_on_github_after_the_issues_were_read_are_ignored(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2, 3)
    sync_and_take_on(client, project["id"])

    github.link_sub_issue(REPO, 1, 2)
    github.link_blocker(REPO, 3, 2)
    sync_and_take_on(client, project["id"])

    assert parent_number(client, 2) is None
    assert blocker_numbers(client, 3) == []
    assert github.link_reads == [(REPO, (1, 2, 3))]


def test_a_new_issue_gets_its_links_when_it_comes_onto_the_board(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2)
    sync_and_take_on(client, project["id"])

    open_issues(github, 3)
    github.link_sub_issue(REPO, 1, 3)
    github.link_blocker(REPO, 3, 2)
    sync_and_take_on(client, project["id"])

    assert parent_number(client, 3) == 1
    assert blocker_numbers(client, 3) == [2]
    assert github.link_reads[-1] == (REPO, (3,))


def test_a_parent_you_set_is_kept_also_before_the_first_copy(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2, 3)
    sync_and_take_on(client, project["id"])
    set_parent(client, task_id(client, 2), task_id(client, 3))
    github.link_sub_issue(REPO, 1, 2)

    forget_that_links_were_read(client)
    sync_and_take_on(client, project["id"])

    assert parent_number(client, 2) == 3


def test_a_parent_you_took_away_before_the_first_copy_is_not_brought_back(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2, 3)
    sync_and_take_on(client, project["id"])
    set_parent(client, task_id(client, 2), task_id(client, 3))
    set_parent(client, task_id(client, 2), None)
    github.link_sub_issue(REPO, 1, 2)

    forget_that_links_were_read(client)
    sync_and_take_on(client, project["id"])

    assert parent_number(client, 2) is None


def test_a_parent_you_took_away_after_the_copy_is_not_brought_back(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2)
    github.link_sub_issue(REPO, 1, 2)
    sync_and_take_on(client, project["id"])
    set_parent(client, task_id(client, 2), None)

    sync_and_take_on(client, project["id"])
    forget_that_links_were_read(client)  # even once the links are read again
    sync_and_take_on(client, project["id"])

    assert parent_number(client, 2) is None


def test_a_blocker_you_removed_is_not_brought_back_and_one_you_set_is_kept(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2, 3)
    github.link_blocker(REPO, 3, 1)
    sync_and_take_on(client, project["id"])
    unblock(client, task_id(client, 3), task_id(client, 1))
    block(client, task_id(client, 3), task_id(client, 2))

    sync_and_take_on(client, project["id"])
    forget_that_links_were_read(client)
    sync_and_take_on(client, project["id"])

    assert blocker_numbers(client, 3) == [2]


def test_a_blocker_removed_before_the_first_copy_is_not_brought_back(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2)
    sync_and_take_on(client, project["id"])
    block(client, task_id(client, 2), task_id(client, 1))
    unblock(client, task_id(client, 2), task_id(client, 1))
    github.link_blocker(REPO, 2, 1)

    forget_that_links_were_read(client)
    sync_and_take_on(client, project["id"])

    assert blocker_numbers(client, 2) == []


def test_a_link_that_would_form_a_loop_is_skipped_and_logged_and_the_sync_succeeds(
    client: TestClient, github: FakeGitHub, project: dict, caplog: pytest.LogCaptureFixture
) -> None:
    open_issues(github, 1, 2, 3, 4)
    github.link_sub_issue(REPO, 1, 2)
    github.link_sub_issue(REPO, 2, 1)
    github.link_blocker(REPO, 3, 4)
    github.link_blocker(REPO, 4, 3)

    with caplog.at_level(logging.WARNING):
        status = sync_and_take_on(client, project["id"])

    assert status["last_error"] is None
    parents = [parent_number(client, 1), parent_number(client, 2)]
    assert sorted(p for p in parents if p) in ([1], [2])  # the second link would loop
    blockers = blocker_numbers(client, 3) + blocker_numbers(client, 4)
    assert len(blockers) == 1
    assert "did not copy" in caplog.text
    sync_and_take_on(client, project["id"])  # and it is not tried again
    assert caplog.text.count("did not copy") == 2


def test_a_blocker_above_or_below_the_task_is_skipped(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2)
    github.link_sub_issue(REPO, 1, 2)
    github.link_blocker(REPO, 2, 1)

    sync_and_take_on(client, project["id"])

    assert parent_number(client, 2) == 1
    assert blocker_numbers(client, 2) == []


def test_a_link_that_would_loop_through_the_tree_is_skipped(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2, 3)
    github.link_sub_issue(REPO, 1, 2)  # 1 waits for its child 2
    github.link_blocker(REPO, 3, 1)  # 3 is blocked by 1
    github.link_blocker(REPO, 2, 3)  # 2 blocked by 3: a loop through the tree

    sync_and_take_on(client, project["id"])

    copied = blocker_numbers(client, 3) + blocker_numbers(client, 2)
    assert len(copied) == 1  # the second of the two would close the loop


def test_a_repo_without_the_features_syncs_as_before(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.unavailable = {"sub-issues", "dependencies"}
    open_issues(github, 1, 2)

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"] is None
    assert [t["issue_number"] for t in board(client, project["id"])["later"]] == [1, 2]
    assert parent_number(client, 2) is None


def test_failing_to_read_links_does_not_fail_the_sync_and_is_tried_at_the_next(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2)
    github.link_sub_issue(REPO, 1, 2)
    github.links_failure = "GitHub is busy."

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"] is None
    assert [t["issue_number"] for t in board(client, project["id"])["later"]] == [1, 2]
    github.links_failure = None
    sync_and_take_on(client, project["id"])
    assert parent_number(client, 2) == 1


def test_a_sync_of_a_hundred_issues_reads_links_in_one_request_and_then_in_none(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, *range(1, 101))
    github.link_sub_issue(REPO, 1, 2)

    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, project["id"])

    assert len(github.link_reads) == 1
    assert github.link_reads[0][1] == tuple(range(1, 101))


def test_links_are_read_again_only_for_tasks_never_read(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2)
    sync_and_take_on(client, project["id"])
    github.close_issue(REPO, 2)
    sync_and_take_on(client, project["id"])  # a closed Issue is read no more than an open one
    open_issues(github, 3)
    sync_and_take_on(client, project["id"])

    assert github.link_reads == [(REPO, (1, 2)), (REPO, (3,))]


def test_deleting_a_task_drops_the_links_it_waits_to_copy(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 2)
    github.link_sub_issue(REPO, 1, 2)
    sync_and_take_on(client, project["id"])
    assert len(pending(client)) == 1

    assert client.delete(f"/api/tasks/{task_id(client, 2)}").status_code == 204

    assert pending(client) == []


def test_a_task_unlinked_and_linked_again_has_its_links_read_again(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_issues(github, 1, 2)
    sync_and_take_on(client, project["id"])
    second = task_id(client, 2)
    github.remove_issue(REPO, 2)
    sync_and_take_on(client, project["id"])  # its Issue is gone: the Task is Local
    open_issues(github, 2)
    github.link_sub_issue(REPO, 1, 2)

    assert client.post(f"/api/tasks/{second}/link", json={"issue_number": 2}).status_code == 200
    sync_and_take_on(client, project["id"])

    assert parent_number(client, 2) == 1
