"""Sync's reaction to Issues that are closed, reopened or gone."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved, open_and_sync
from intake_helpers import sync_and_take_on
from sqlmodel import Session
from test_archiving import archive, unarchive
from test_projects import make_project
from test_sync import REPO, numbers, unexpected
from test_tasks import board, make_task, titles

from cdeck.board import labels
from cdeck.workflows.models import Run

CLOSED_AT = datetime(2026, 3, 4, 5, 6, 7, tzinfo=UTC)
RECLOSED_AT = datetime(2026, 3, 5, 6, 7, 8, tzinfo=UTC)


def full_board(client: TestClient, project_id: int) -> dict:
    """The board's Tasks, with the whole of Done however long ago its Tasks finished.

    The Sync status is left out: every Sync changes it.
    """
    state = client.get(f"/api/projects/{project_id}/board", params={"all_done": True}).json()
    del state["sync_status"]
    return state


def positions(tasks: list[dict]) -> list[int]:
    return [t["position"] for t in tasks]


@pytest.mark.parametrize("column", ["now", "next", "later"])
def test_an_issue_closed_as_completed_moves_its_task_to_done_at_the_close_time(
    client: TestClient, github: FakeGitHub, project: dict, column: str
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], column)
    github.close_issue(REPO, 1, "completed", CLOSED_AT)

    sync_and_take_on(client, project["id"])

    state = full_board(client, project["id"])
    [done] = state["done"]
    assert done["id"] == task["id"]
    assert done["finished_at"].startswith("2026-03-04T05:06:07")
    assert state["now"] == state["next"] == state["later"] == []


def test_a_task_already_in_done_keeps_its_finish_time_when_its_issue_closes(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], "done")
    [before] = full_board(client, project["id"])["done"]
    github.close_issue(REPO, 1, "completed", CLOSED_AT)

    sync_and_take_on(client, project["id"])

    [done] = full_board(client, project["id"])["done"]
    assert done["finished_at"] == before["finished_at"]


@pytest.mark.parametrize("reason", [None, "something_new"])
def test_an_issue_closed_without_a_recognised_reason_counts_as_completed(
    client: TestClient, github: FakeGitHub, project: dict, reason: str | None
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, reason, CLOSED_AT)

    sync_and_take_on(client, project["id"])

    assert [t["id"] for t in full_board(client, project["id"])["done"]] == [task["id"]]


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
@pytest.mark.parametrize("reason", ["not_planned", "duplicate"])
def test_an_issue_closed_as_not_planned_or_duplicate_moves_its_task_to_done_as_wontfix(
    client: TestClient, github: FakeGitHub, project: dict, reason: str, column: str
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], column)
    github.close_issue(REPO, 1, reason, CLOSED_AT)

    sync_and_take_on(client, project["id"])

    state = full_board(client, project["id"])
    assert [t["id"] for t in state["done"]] == [task["id"]]
    assert state["now"] == state["next"] == state["later"] == []
    after = client.get(f"/api/tasks/{task['id']}").json()
    assert [(x["name"], x["origin"]) for x in after["labels"]] == [("wontfix", "cdeck")]


def test_a_task_closed_as_not_planned_keeps_its_notes_labels_blockers_and_children(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task, blocked, child] = open_and_sync(client, github, project, 1, 2, 3)
    tid = task["id"]
    assert client.post(f"/api/tasks/{tid}/labels", json={"name": "wayfinder:map"}).status_code < 300
    assert client.post(f"/api/tasks/{tid}/notes", json={"text": "a thought"}).status_code < 300
    assert (
        client.post(f"/api/tasks/{blocked['id']}/blockers", json={"blocker_id": tid}).status_code
        < 300
    )
    assert client.put(f"/api/tasks/{child['id']}/parent", json={"parent_id": tid}).status_code < 300
    moved(client, child["id"], "done")
    github.close_issue(REPO, 1, "not_planned")

    sync_and_take_on(client, project["id"])

    after = client.get(f"/api/tasks/{tid}").json()
    assert after["column"] == "done"
    assert sorted(x["name"] for x in after["labels"]) == ["wayfinder:map", "wontfix"]
    assert [n["text"] for n in client.get(f"/api/tasks/{tid}/notes").json()] == ["a thought"]
    waiting = client.get(f"/api/tasks/{blocked['id']}").json()
    assert waiting["blocked"] is False
    assert waiting["freed_by_wontfix"] == [tid]
    assert client.get(f"/api/tasks/{child['id']}").json()["parent_id"] == tid


def test_a_wontfix_you_set_yourself_is_not_taken_off_when_the_issue_reopens(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    assert (
        client.post(f"/api/tasks/{task['id']}/labels", json={"name": "wontfix"}).status_code < 300
    )
    close_and_sync(client, github, project, 1, "not_planned")
    github.reopen_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    after = client.get(f"/api/tasks/{task['id']}").json()
    assert [(x["name"], x["origin"]) for x in after["labels"]] == [("wontfix", "user")]


def test_a_wontfix_set_by_the_run_of_a_task_since_deleted_is_not_taken_off_when_the_issue_reopens(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    parent = make_task(client, project["id"], "parent")
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=parent["id"],
            workflow_id="triage",
            workflow_name="triage",
            workflow={},
            task_title="parent",
            state="completed",
        )
        db.add(run)
        db.flush()
        labels.put_label(db, task["id"], "wontfix", "cdeck", run.id)
        db.commit()
    assert client.delete(f"/api/tasks/{parent['id']}").status_code < 300
    close_and_sync(client, github, project, 1)
    github.reopen_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    after = client.get(f"/api/tasks/{task['id']}").json()
    assert after["column"] == "later"
    assert [(x["name"], x["origin"]) for x in after["labels"]] == [("wontfix", "cdeck")]


@pytest.mark.parametrize("column", ["now", "next", "later"])
def test_a_task_dragged_out_of_done_stays_put_while_its_issue_stays_closed(
    client: TestClient, github: FakeGitHub, project: dict, column: str
) -> None:
    [task, _] = open_and_sync(client, github, project, 1, 2)
    github.close_issue(REPO, 1)
    sync_and_take_on(client, project["id"])
    moved(client, task["id"], column, 0)
    before = full_board(client, project["id"])

    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, project["id"])

    assert full_board(client, project["id"]) == before


def close_sync_and_reclose(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    number: int,
    column: str,
    reason: str | None,
) -> None:
    """Sync an Issue's close, put its Task in `column`, then reopen and re-close the Issue as
    `reason`, a day later, before the next Sync.
    """
    github.close_issue(REPO, number, "completed", CLOSED_AT)
    sync_and_take_on(client, project["id"])
    task = next(t for t in full_board(client, project["id"])["done"] if t["issue_number"] == number)
    moved(client, task["id"], column, 0)
    github.reopen_issue(REPO, number)
    github.close_issue(REPO, number, reason, RECLOSED_AT)


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
@pytest.mark.parametrize("reason", ["not_planned", "duplicate"])
def test_an_issue_reclosed_as_not_planned_between_two_syncs_finishes_its_task_as_wontfix(
    client: TestClient, github: FakeGitHub, project: dict, reason: str, column: str
) -> None:
    [task, _] = open_and_sync(client, github, project, 1, 2)
    close_sync_and_reclose(client, github, project, 1, column, reason)

    sync_and_take_on(client, project["id"])

    state = full_board(client, project["id"])
    [done] = state["done"]
    assert done["id"] == task["id"]
    assert done["finished_at"].startswith("2026-03-05T06:07:08")
    assert [x["name"] for x in done["labels"]] == ["wontfix"]


def test_an_issue_reclosed_as_completed_between_two_syncs_loses_the_wontfix_of_the_first_close(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, "not_planned", CLOSED_AT)
    sync_and_take_on(client, project["id"])
    github.reopen_issue(REPO, 1)
    github.close_issue(REPO, 1, "completed", RECLOSED_AT)

    sync_and_take_on(client, project["id"])

    [done] = full_board(client, project["id"])["done"]
    assert done["id"] == task["id"]
    assert done["labels"] == []


def test_the_columns_a_task_leaves_and_enters_are_renumbered(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    first, second, third = open_and_sync(client, github, project, 1, 2, 3)
    mine = make_task(client, project["id"], "mine", column="done")
    moved(client, first["id"], "next")
    moved(client, second["id"], "next")
    make_task(client, project["id"], "after", column="next")
    make_task(client, project["id"], "last", column="later")
    github.close_issue(REPO, 1)
    github.close_issue(REPO, 3, "not_planned")

    sync_and_take_on(client, project["id"])

    state = full_board(client, project["id"])
    assert titles(state["next"]) == ["issue 2", "after"]
    assert positions(state["next"]) == [0, 1]
    assert titles(state["later"]) == ["last"]
    assert positions(state["later"]) == [0]
    assert {t["id"]: t["position"] for t in state["done"]} == {
        mine["id"]: 0,
        first["id"]: 1,
        third["id"]: 2,
    }


def test_closing_a_task_in_now_renumbers_the_strip_shared_by_all_projects(
    client: TestClient, github: FakeGitHub, project: dict, tmp_path: Path
) -> None:
    other = make_project(client, tmp_path, "other")
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], "now")
    make_task(client, other["id"], "theirs", column="now")
    github.close_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    strip = full_board(client, project["id"])["now"]
    assert titles(strip) == ["theirs"]
    assert positions(strip) == [0]


def close_and_sync(
    client: TestClient, github: FakeGitHub, project: dict, number: int, reason: str = "completed"
) -> None:
    github.close_issue(REPO, number, reason)
    sync_and_take_on(client, project["id"])


def test_a_reopened_issue_returns_its_done_task_to_the_bottom_of_later(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task, _] = open_and_sync(client, github, project, 1, 2)
    mine = make_task(client, project["id"], "mine", column="done")
    close_and_sync(client, github, project, 1)
    github.reopen_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    state = full_board(client, project["id"])
    assert [t["id"] for t in state["done"]] == [mine["id"]]
    assert positions(state["done"]) == [0]
    assert titles(state["later"]) == ["issue 2", "issue 1"]
    assert positions(state["later"]) == [0, 1]
    assert state["later"][1]["id"] == task["id"]
    assert state["later"][1]["finished_at"] is None


@pytest.mark.parametrize("column", ["now", "next", "later"])
def test_a_reopened_issue_leaves_a_task_outside_done_where_it_is(
    client: TestClient, github: FakeGitHub, project: dict, column: str
) -> None:
    [task, _] = open_and_sync(client, github, project, 1, 2)
    close_and_sync(client, github, project, 1)
    moved(client, task["id"], column, 0)
    before = full_board(client, project["id"])
    github.reopen_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    # Only what the Task says of its Issue changes.
    [card] = [card for card in before[column] if card["id"] == task["id"]]
    assert card["issue_state"] == "closed"
    card["issue_state"] = "open"
    assert full_board(client, project["id"]) == before


def test_a_task_dragged_to_done_after_its_issue_reopened_stays_there(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    close_and_sync(client, github, project, 1)
    github.reopen_issue(REPO, 1)
    sync_and_take_on(client, project["id"])
    moved(client, task["id"], "done")
    before = full_board(client, project["id"])

    sync_and_take_on(client, project["id"])

    assert full_board(client, project["id"]) == before


def test_a_task_dragged_to_done_while_its_issue_is_open_stays_there(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    moved(client, task["id"], "done")
    before = full_board(client, project["id"])

    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, project["id"])

    assert full_board(client, project["id"]) == before


@pytest.mark.parametrize("reason", ["not_planned", "duplicate"])
def test_an_issue_closed_as_not_planned_that_is_reopened_returns_its_task_to_later_without_wontfix(
    client: TestClient, github: FakeGitHub, project: dict, reason: str
) -> None:
    [task, _] = open_and_sync(client, github, project, 1, 2)
    moved(client, task["id"], "next")
    close_and_sync(client, github, project, 1, reason)
    github.reopen_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    state = full_board(client, project["id"])
    assert numbers(state["later"]) == [2, 1]
    assert state["next"] == state["done"] == []
    assert state["later"][1]["id"] == task["id"]
    assert state["later"][1]["labels"] == []


@pytest.mark.parametrize("issue_closed", [False, True])
@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
def test_a_task_whose_issue_is_gone_becomes_a_local_task_where_it_is(
    client: TestClient, github: FakeGitHub, project: dict, column: str, issue_closed: bool
) -> None:
    github.open_issue(REPO, 1, "Fix the login", body="It breaks.", labels=("bug",))
    github.open_issue(REPO, 2)
    sync_and_take_on(client, project["id"])
    task = board(client, project["id"])["later"][0]
    if issue_closed:
        close_and_sync(client, github, project, 1)
    moved(client, task["id"], column, 0)
    before = client.get(f"/api/tasks/{task['id']}").json()
    github.remove_issue(REPO, 1)

    sync_and_take_on(client, project["id"])

    local = client.get(f"/api/tasks/{task['id']}").json()
    assert (local["title"], local["body"]) == ("Fix the login", "It breaks.")
    for kept in ("column", "position", "finished_at"):
        assert local[kept] == before[kept]
    assert local["issue_number"] is None
    assert local["issue_url"] is None
    assert [x["name"] for x in local["labels"]] == ["bug"]  # cdeck's own, kept
    edited = client.patch(f"/api/tasks/{task['id']}", json={"title": "Mine", "body": "now"})
    assert edited.status_code == 200
    assert (edited.json()["title"], edited.json()["body"]) == ("Mine", "now")


def test_sync_leaves_a_task_alone_once_it_has_become_local(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.remove_issue(REPO, 1)
    sync_and_take_on(client, project["id"])
    github.open_issue(REPO, 1, "back again")  # the number now belongs to a Task of its own

    sync_and_take_on(client, project["id"])

    later = board(client, project["id"])["later"]
    assert titles(later) == ["issue 1", "back again"]
    assert numbers(later) == [None, 1]


@pytest.mark.parametrize(
    "make_fail",
    [
        lambda github: setattr(github, "failure", "error connecting to api.github.com"),
        lambda github: github.remove_repo(REPO),
    ],
    ids=["offline", "repo not found"],
)
def test_a_failed_sync_never_takes_issues_to_be_gone(
    client: TestClient, github: FakeGitHub, project: dict, make_fail
) -> None:
    open_and_sync(client, github, project, 1, 2)
    github.close_issue(REPO, 1)
    succeeded = sync_and_take_on(client, project["id"])
    github.close_issue(REPO, 2, "not_planned")
    before = full_board(client, project["id"])
    make_fail(github)

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"]
    assert status["last_synced_at"] == succeeded["last_synced_at"]
    assert full_board(client, project["id"]) == before


def test_closes_and_removals_are_undone_if_the_rest_of_the_sync_cannot_be_applied(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    open_and_sync(client, github, project, 1, 2, 3)
    github.close_issue(REPO, 1)
    github.close_issue(REPO, 2, "not_planned")
    github.remove_issue(REPO, 3)
    github.open_issue(REPO, 4, title=None)  # cannot be stored
    before = full_board(client, project["id"])

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"] == unexpected("IntegrityError")
    assert full_board(client, project["id"]) == before


@pytest.mark.parametrize("change", ["close_issue", "remove_issue"])
def test_a_task_deleted_while_the_snapshot_was_fetched_stays_deleted(
    client: TestClient, github: FakeGitHub, project: dict, change: str
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    getattr(github, change)(REPO, 1)
    github.during_fetch = lambda: client.delete(f"/api/tasks/{task['id']}")

    status = sync_and_take_on(client, project["id"])

    assert status["last_error"] is None
    state = full_board(client, project["id"])
    assert [state[c] for c in ("now", "next", "later", "done")] == [[], [], [], []]


def test_an_unarchived_project_catches_up_on_its_next_sync(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    done, dropped, revived = open_and_sync(client, github, project, 1, 2, 3)
    close_and_sync(client, github, project, 3)
    archive(client, project["id"])
    github.close_issue(REPO, 1, "completed", CLOSED_AT)
    github.close_issue(REPO, 2, "not_planned")
    github.reopen_issue(REPO, 3)
    github.open_issue(REPO, 4, "issue 4")
    assert client.post(f"/api/projects/{project['id']}/sync").status_code == 409
    unarchive(client, project["id"])

    sync_and_take_on(client, project["id"])

    state = full_board(client, project["id"])
    assert sorted(t["id"] for t in state["done"]) == sorted([done["id"], dropped["id"]])
    assert titles(state["later"]) == ["issue 3", "issue 4"]
    assert state["later"][0]["id"] == revived["id"]


def test_a_task_closes_again_after_a_reopening(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    close_and_sync(client, github, project, 1)
    github.reopen_issue(REPO, 1)
    sync_and_take_on(client, project["id"])

    close_and_sync(client, github, project, 1)

    assert [t["id"] for t in full_board(client, project["id"])["done"]] == [task["id"]]


def test_an_edit_made_just_before_a_close_shows_on_the_task(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.edit_issue(REPO, 1, title="Final title", body="Final body", labels=("bug",))
    github.close_issue(REPO, 1, "completed", CLOSED_AT)

    sync_and_take_on(client, project["id"])

    [done] = full_board(client, project["id"])["done"]
    assert done["id"] == task["id"]
    assert (done["title"], done["body"]) == ("Final title", "Final body")
    assert done["labels"] == []  # the Issue was copied once, before it was labelled


@pytest.mark.parametrize("column", ["next", "done"])
def test_an_edit_to_a_closed_issue_shows_on_the_task_and_moves_nothing(
    client: TestClient, github: FakeGitHub, project: dict, column: str
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, "completed", CLOSED_AT)
    sync_and_take_on(client, project["id"])
    moved(client, task["id"], column)
    before = client.get(f"/api/tasks/{task['id']}").json()
    github.edit_issue(REPO, 1, title="Reworded", body="More detail", labels=("docs",))

    sync_and_take_on(client, project["id"])

    after = client.get(f"/api/tasks/{task['id']}").json()
    assert (after["title"], after["body"]) == ("Reworded", "More detail")
    assert after["updated_at"] != before["updated_at"]
    for kept in ("column", "position", "finished_at"):
        assert after[kept] == before[kept]
    sync_and_take_on(client, project["id"])
    assert client.get(f"/api/tasks/{task['id']}").json() == after


@pytest.mark.parametrize("column", ["now", "next", "later"])
@pytest.mark.parametrize("reason", ["completed", None, "something_new"])
def test_an_issue_reclosed_between_two_syncs_returns_its_task_to_done_at_the_new_close_time(
    client: TestClient, github: FakeGitHub, project: dict, reason: str | None, column: str
) -> None:
    [task, _] = open_and_sync(client, github, project, 1, 2)
    close_sync_and_reclose(client, github, project, 1, column, reason)
    mine = make_task(client, project["id"], "mine", column="done")

    sync_and_take_on(client, project["id"])

    state = full_board(client, project["id"])
    done = {t["id"]: t for t in state["done"]}
    assert {i: t["position"] for i, t in done.items()} == {mine["id"]: 0, task["id"]: 1}
    assert done[task["id"]]["finished_at"].startswith("2026-03-05T06:07:08")
    assert task["id"] not in [t["id"] for t in state[column]]


def test_a_task_in_done_takes_the_new_close_time_and_keeps_its_stored_position(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    close_sync_and_reclose(client, github, project, 1, "done", "completed")
    make_task(client, project["id"], "mine", column="done")
    before = {t["id"]: t for t in full_board(client, project["id"])["done"]}

    sync_and_take_on(client, project["id"])

    done = {t["id"]: t for t in full_board(client, project["id"])["done"]}
    after, was = done.pop(task["id"]), before.pop(task["id"])
    assert after["position"] == was["position"] == 0
    assert after["finished_at"].startswith("2026-03-05T06:07:08")
    assert after["updated_at"] != was["updated_at"]
    assert done == before  # the other Task in Done is untouched


@pytest.mark.parametrize("column", ["now", "next", "later", "done"])
@pytest.mark.parametrize("reason", ["completed", "not_planned", "duplicate"])
def test_an_unchanged_close_time_moves_nothing_whatever_the_reason(
    client: TestClient, github: FakeGitHub, project: dict, reason: str, column: str
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    github.close_issue(REPO, 1, "completed", CLOSED_AT)
    sync_and_take_on(client, project["id"])
    moved(client, task["id"], column)
    before = full_board(client, project["id"])
    github.reopen_issue(REPO, 1)
    github.close_issue(REPO, 1, reason, CLOSED_AT)

    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, project["id"])

    assert full_board(client, project["id"]) == before


def test_a_reclose_moves_its_task_only_on_the_first_sync_to_see_it(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    [task] = open_and_sync(client, github, project, 1)
    close_sync_and_reclose(client, github, project, 1, "next", "completed")
    sync_and_take_on(client, project["id"])
    moved(client, task["id"], "later")
    before = full_board(client, project["id"])

    sync_and_take_on(client, project["id"])

    assert full_board(client, project["id"]) == before
