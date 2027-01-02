"""A press of Merge waits for the checks of the commit it pushed (ADR-0086), through the HTTP API
with the fake GitHub, the fake git and the time of `merge_pacing`: what is merged and what is not,
how a wait is given up, and that nothing else waits with it.
"""

import contextlib
import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from anyio import to_thread
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from httpx2 import Response
from merge_pacing import SkippingPacing
from sqlmodel import Session
from test_background_merge import body_of, post, progress, refused
from test_merge_by_hand import assessed, head_of, kinds, task, task_of  # noqa: F401
from test_sync import REPO, sync
from test_tasks import make_task
from test_unmerged_blockers import AGENT, a_workflow, the_repo_exists  # noqa: F401
from worktree_helpers import updated

from cdeck.board import (
    merge_finishes_children,
    merge_progress,
    merge_waiting,
    merging,
    pull_requests,
)
from cdeck.board.models import Task
from cdeck.github import Checks, FailedCheck, GitHubError
from cdeck.workflows import occupancy

# ruff: noqa: F811  (the `task` fixture of test_merge_by_hand)
pytestmark = pytest.mark.parallel_sessions(repo=True)

RUNNING = Checks("running")
PASSED = Checks("passed")
NONE = Checks("none")


@pytest.fixture
def head(git: FakeGit, project: dict, task: dict) -> str:
    return head_of(git, project, task)


def checks(github: FakeGitHub, head: str, found: Checks) -> None:
    github.set_checks(REPO, head, found)


def failed(*names: str, running: bool = False) -> Checks:
    return Checks("failed", tuple(FailedCheck(n) for n in names), running=running)


def pressed(client: TestClient, task: dict, **extra: object) -> dict:
    """Press Merge and let the merge end: what the progress says came of it."""
    response = post(client, task["id"], body_of(client, task["id"]) | extra)
    assert response.status_code == 202, response.text
    return progress(client, task["id"])


def merges(github: FakeGitHub) -> int:
    return kinds(github).count("merge")


def at(pacing: SkippingPacing, seconds: int, happens: Callable[[], object]) -> None:
    """Have `happens` before the look `seconds` into the wait."""
    assert seconds % 15 == 0
    looks = seconds // 15
    left = looks - len(pacing.between_looks)
    assert left > 0
    pacing.between_looks += [lambda: None] * (left - 1) + [happens]


def not_merged(
    client: TestClient, github: FakeGitHub, task: dict, found: dict, reason: str
) -> None:
    assert (found["state"], found["reason"]) == ("failed", reason), found
    assert merges(github) == 0
    assert task_of(client, task)["column"] != "done"


# --- the checks decide ------------------------------------------------------------------------


def test_running_checks_are_not_merged_past(
    client: TestClient, github: FakeGitHub, task: dict, head: str
) -> None:
    checks(github, head, RUNNING)

    response = post(client, task["id"], body_of(client, task["id"]))

    assert response.status_code == 202, response.text
    assert merges(github) == 0


def test_the_merge_is_made_once_running_checks_passed(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, RUNNING)
    before: list[int] = []

    def pass_them() -> None:
        before.append(merges(github))
        checks(github, head, PASSED)

    at(merge_pacing, 120, pass_them)

    found = pressed(client, task)

    assert (found["state"], found["result"]["finished"]) == ("merged", True), found
    assert before == [0]
    assert merge_pacing.elapsed == timedelta(seconds=120)
    [merge] = [w for w in github.writes if w[0] == "merge"]
    assert merge[3:] == ("merge", head)  # by the method of the press, expecting that commit


def test_a_check_that_fails_is_named_and_nothing_is_merged(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, RUNNING)
    at(merge_pacing, 30, lambda: checks(github, head, failed("ci / test")))

    found = pressed(client, task)

    not_merged(client, github, task, found, "merge_check_failed")
    assert "ci / test" in found["message"]
    assert github.open_pull_request(REPO, task["worktree_branch"]) is not None


def test_a_failed_check_ends_the_wait_while_another_still_runs(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, failed("lint", running=True))

    not_merged(client, github, task, pressed(client, task), "merge_check_failed")
    assert merge_pacing.elapsed == timedelta(0)


@pytest.mark.parametrize("first", [NONE, PASSED], ids=["none", "passed"])
def test_a_check_that_appears_late_still_stops_the_merge(
    client: TestClient,
    github: FakeGitHub,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    first: Checks,
) -> None:
    checks(github, head, first)
    at(merge_pacing, 30, lambda: checks(github, head, failed("slow")))

    not_merged(client, github, task, pressed(client, task), "merge_check_failed")


@pytest.mark.parametrize(
    "found", [NONE, Checks("passed", none_succeeded=True)], ids=["no CI", "skipped or neutral"]
)
def test_no_checks_and_skipped_ones_allow_the_merge_after_a_minute(
    client: TestClient,
    github: FakeGitHub,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    found: Checks,
) -> None:
    checks(github, head, found)

    assert pressed(client, task)["state"] == "merged"
    assert merge_pacing.elapsed == timedelta(seconds=60)


def test_checks_that_cannot_be_read_are_asked_again(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, PASSED)
    body = body_of(client, task["id"])
    github.checks_failure = "GitHub is down"
    at(merge_pacing, 300, lambda: setattr(github, "checks_failure", None))

    assert post(client, task["id"], body).status_code == 202

    assert progress(client, task["id"])["state"] == "merged"
    assert merge_pacing.elapsed == timedelta(seconds=300)


def test_checks_never_read_are_given_up_after_an_hour(
    client: TestClient, github: FakeGitHub, task: dict, merge_pacing: SkippingPacing
) -> None:
    body = body_of(client, task["id"])
    github.checks_failure = "GitHub is down"

    assert post(client, task["id"], body).status_code == 202

    not_merged(client, github, task, progress(client, task["id"]), "merge_checks_unread")
    assert merge_pacing.elapsed == timedelta(minutes=60)


def test_checks_still_running_after_an_hour_are_given_up(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, RUNNING)

    not_merged(client, github, task, pressed(client, task), "merge_checks_timeout")
    assert merge_pacing.elapsed == timedelta(minutes=60)


@pytest.mark.parametrize("recovers", [True, False], ids=["recovers", "for an hour"])
def test_a_branch_github_cannot_say_of_just_before_merging_is_not_merged_blind(
    client: TestClient,
    github: FakeGitHub,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    monkeypatch: pytest.MonkeyPatch,
    recovers: bool,
) -> None:
    checks(github, head, PASSED)
    body = body_of(client, task["id"])
    real = github.default_branch
    down = [True]

    def default_branch(repo: str) -> str:
        if down[0] and merge_pacing.elapsed >= timedelta(seconds=60):
            raise GitHubError("GitHub is down")
        return real(repo)

    monkeypatch.setattr(github, "default_branch", default_branch)
    if recovers:
        at(merge_pacing, 120, lambda: down.__setitem__(0, False))

    assert post(client, task["id"], body).status_code == 202

    found = progress(client, task["id"])
    if recovers:
        assert found["state"] == "merged", found
    else:
        not_merged(client, github, task, found, "github_unavailable")
        assert merge_pacing.elapsed == timedelta(minutes=60)


# --- what changed while it waited -------------------------------------------------------------


def a_commit(client, git, github, project, task) -> None:
    git.commit_on_branch(Path(project["working_dir"]), task["worktree_branch"])


def a_push_by_another(client, git, github, project, task) -> None:
    github.open_pull_request_on(REPO, task["worktree_branch"], head="a" * 40)


def a_conflict(client, git, github, project, task) -> None:
    git.default_clashes[Path(project["working_dir"]), task["worktree_branch"]] = ["README.md"]


def another_base(client, git, github, project, task) -> None:
    github.open_pull_request_on(REPO, task["worktree_branch"], base="release")


def closed(client, git, github, project, task) -> None:
    github.close_pull_request(REPO, task["worktree_branch"])


def no_repo(client, git, github, project, task) -> None:
    updated(client, project["id"], github_repo=None)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (a_commit, "branch_moved"),
        (a_push_by_another, "branch_moved"),
        (a_conflict, "conflict"),
        (another_base, "wrong_base"),
        (closed, "merge_refused"),
        (no_repo, "unavailable"),
    ],
)
def test_what_changed_while_the_checks_ran_is_not_merged(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    change: Callable,
    reason: str,
) -> None:
    checks(github, head, RUNNING)

    def happens() -> None:
        change(client, git, github, project, task)
        checks(github, head, PASSED)

    at(merge_pacing, 60, happens)

    not_merged(client, github, task, pressed(client, task), reason)


@pytest.mark.parametrize("in_the_way", ["unfinished_task_ids", "has_stopping_step"])
def test_a_run_or_a_stopping_step_in_the_way_just_before_merging_is_not_merged(
    client: TestClient,
    github: FakeGitHub,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    monkeypatch: pytest.MonkeyPatch,
    in_the_way: str,
) -> None:
    checks(github, head, PASSED)

    def appears() -> None:
        if in_the_way == "has_stopping_step":
            monkeypatch.setattr(occupancy, "has_stopping_step", lambda *_: True)
        else:
            monkeypatch.setattr(pull_requests, "_has_unfinished_run", lambda *_: True)

    at(merge_pacing, 60, appears)

    not_merged(client, github, task, pressed(client, task), "unavailable")


def test_merged_on_github_meanwhile_finishes_the_task_without_merging_again(
    client: TestClient,
    github: FakeGitHub,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checks(github, head, RUNNING)
    branch = task["worktree_branch"]

    def by_hand() -> None:
        number = int(github.open_pull_request(REPO, branch).rsplit("/", 1)[1])
        github.close_pull_request(REPO, branch)
        github.merge_pull_request(REPO, branch, number, head_commit=head)

    at(merge_pacing, 30, by_hand)
    real = merging.finish_after_merge
    stops: list[int] = []

    def finishing(*arguments):  # as the Task is finished
        stops.append(stop(client, task["id"]).status_code)
        return real(*arguments)

    monkeypatch.setattr(merging, "finish_after_merge", finishing)

    found = pressed(client, task)
    assert stops == [409]  # there is nothing left to stop

    assert (found["state"], found["result"]["finished"]) == ("merged", True), found
    assert merges(github) == 0
    assert task_of(client, task)["column"] == "done"


# --- no wait ----------------------------------------------------------------------------------


def test_merging_without_waiting_merges_at_once(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, failed("lint"))

    assert pressed(client, task, skip_checks=True)["state"] == "merged"
    assert merge_pacing.elapsed == timedelta(0) and github.check_reads == []


def test_a_project_that_does_not_wait_for_checks_merges_at_once(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
) -> None:
    assert assessed(client, task["id"])["waits_for_checks"] is True
    updated(client, project["id"], wait_for_checks=False)
    assert assessed(client, task["id"])["waits_for_checks"] is False
    checks(github, head, RUNNING)

    assert pressed(client, task)["state"] == "merged"
    assert merge_pacing.elapsed == timedelta(0) and github.check_reads == []


def test_there_is_nothing_to_wait_for_once_github_merged_the_head(
    client: TestClient, github: FakeGitHub, task: dict, head: str
) -> None:
    github.merge_pull_request(REPO, task["worktree_branch"], 7, head_commit=head)

    assert assessed(client, task["id"])["waits_for_checks"] is False


# --- giving it up -----------------------------------------------------------------------------


@contextlib.contextmanager
def waiting(client: TestClient, task_id: int, pacing: SkippingPacing) -> Iterator[None]:
    """A press whose wait is held while the body runs, and then let end."""
    pacing.held = True
    body = body_of(client, task_id)
    answers: list[Response] = []
    thread = threading.Thread(target=lambda: answers.append(post(client, task_id, body)))
    thread.start()
    try:
        assert pacing.reached.wait(30)
        yield
    finally:
        pacing.held = False
        thread.join(30)
    assert [r.status_code for r in answers] == [202]


def ended(client: TestClient) -> None:
    assert merge_progress.of(client.app.state.engine).wait_until_idle(10)


def stop(client: TestClient, task_id: int, **options: object) -> Response:
    return client.post(f"/api/tasks/{task_id}/merge/stop", **options)


def test_stop_waiting_ends_the_wait_and_leaves_the_pull_request_open(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, RUNNING)

    with waiting(client, task["id"], merge_pacing):
        found = progress(client, task["id"])
        assert found["state"] == "working" and found["waiting_seconds"] >= 0
        checks(github, head, PASSED)
        assert stop(client, task["id"]).status_code == 200
        ended(client)

    not_merged(client, github, task, progress(client, task["id"]), "merge_stopped")
    assert github.open_pull_request(REPO, task["worktree_branch"]) is not None
    assert progress(client, task["id"])["waiting_seconds"] is None
    assert pressed(client, task)["state"] == "merged"  # the button works again


def test_a_stop_as_the_merge_begins_is_refused(
    client: TestClient,
    github: FakeGitHub,
    task: dict,
    head: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checks(github, head, PASSED)
    answers: list[Response] = []
    real = github.merge_open_pull_request

    def merging_now(*arguments):
        answers.append(stop(client, task["id"]))
        assert progress(client, task["id"])["waiting_seconds"] is None
        return real(*arguments)

    monkeypatch.setattr(github, "merge_open_pull_request", merging_now)

    assert pressed(client, task)["state"] == "merged"
    refused(answers[0], "merge_not_waiting")


def test_there_is_nothing_to_stop_without_a_waiting_merge(client: TestClient, task: dict) -> None:
    refused(stop(client, task["id"]), "merge_not_waiting")


@pytest.mark.parametrize("and_back", [False, True], ids=["done", "done and back"])
def test_a_task_moved_to_done_is_not_merged(
    client: TestClient,
    github: FakeGitHub,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    and_back: bool,
) -> None:
    checks(github, head, RUNNING)

    def moved() -> None:
        api = f"/api/tasks/{task['id']}/move"
        response = client.post(api, json={"column": "done", "position": 0})
        assert response.status_code == 200, response.text
        if and_back:
            assert client.post(api, json={"column": "next", "position": 0}).status_code == 200
        checks(github, head, PASSED)

    at(merge_pacing, 60, moved)

    assert post(client, task["id"], body_of(client, task["id"])).status_code == 202

    assert merges(github) == 0
    if not and_back:
        assert "moved to Done" in progress(client, task["id"])["message"]


@pytest.mark.parametrize(
    ("moves", "merged"),
    [([], True), (["next"], True), (["next", "done"], False), (["next", None, "done"], False)],
    ids=["stays", "taken out", "out and back", "out and back after a look"],
)
def test_a_task_already_in_done_is_merged_unless_it_is_moved_there_again(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    moves: list[str | None],
    merged: bool,
) -> None:
    def move(column: str) -> None:
        api = f"/api/tasks/{task['id']}/move"
        response = client.post(api, json={"column": column, "position": 0})
        assert response.status_code == 200, response.text

    (Path(task["worktree_path"]) / "notes.txt").write_text("unfinished")  # keeps the Worktree
    move("done")
    assert task_of(client, task)["worktree_path"] == task["worktree_path"]
    checks(github, head, RUNNING)
    looks: list[list[str]] = [[]]
    for column in moves:
        if column is None:  # cdeck looks in between
            looks.append([])
        else:
            looks[-1].append(column)
    for number, columns in enumerate(looks, start=1):
        at(merge_pacing, 15 * number, lambda columns=columns: [move(c) for c in columns])
    at(merge_pacing, 120, lambda: checks(github, head, PASSED))

    found = pressed(client, task)

    assert merges(github) == (1 if merged else 0), found
    if merged:
        assert (found["state"], merge_pacing.elapsed) == ("merged", timedelta(seconds=120)), found
        assert task_of(client, task)["column"] == "done"
    else:
        assert found["reason"] == "merge_stopped" and "moved to Done" in found["message"]


def test_deleting_the_task_ends_the_wait_at_once_and_a_new_task_does_not_inherit_it(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
) -> None:
    checks(github, head, RUNNING)

    with waiting(client, task["id"], merge_pacing):
        checks(github, head, PASSED)
        response = client.delete(
            f"/api/tasks/{task['id']}", params={"stop_session": True, "discard_unfinished": True}
        )
        assert response.status_code == 204, response.text
        ended(client)  # woken by the deletion: the pause is still held
        again = make_task(client, project["id"])
        assert progress(client, again["id"])["state"] == "none"

    assert merges(github) == 0


def test_stopping_cdeck_ends_a_wait_at_once(
    client: TestClient, github: FakeGitHub, task: dict, head: str
) -> None:
    checks(github, head, RUNNING)
    client.app.state.merge_pacing = merge_waiting.RealPacing()
    body = body_of(client, task["id"])
    thread = threading.Thread(target=post, args=(client, task["id"], body))
    thread.start()
    deadline = time.monotonic() + 30
    while progress(client, task["id"]).get("waiting_seconds") is None:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    checks(github, head, PASSED)

    # As a signal to stop sets it (`closed_on_shutdown`). The test client can't send one: on its
    # way out it ends the open requests before it shuts the app down.
    client.app.state.stopping.set()
    thread.join(5)  # a pause lasts 15 s

    assert not thread.is_alive()
    not_merged(client, github, task, progress(client, task["id"]), "merge_stopped")


# --- nothing else waits with it ---------------------------------------------------------------


def test_the_rest_of_cdeck_goes_on_while_a_merge_waits(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
) -> None:
    checks(github, head, RUNNING)
    assert client.portal is not None

    def threads(total: float) -> float:
        limiter = to_thread.current_default_thread_limiter()
        before, limiter.total_tokens = limiter.total_tokens, total
        return before

    before = client.portal.call(threads, 1)  # one thread to answer requests with
    try:
        with waiting(client, task["id"], merge_pacing):
            done: list[bool] = []

            def others() -> None:
                make_task(client, project["id"], "another")
                sync(client, project["id"])
                done.append(client.get(f"/api/tasks/{task['id']}").status_code == 200)

            thread = threading.Thread(target=others, daemon=True)
            thread.start()
            thread.join(20)
            assert done == [True]
            checks(github, head, PASSED)
    finally:
        client.portal.call(threads, before)

    assert progress(client, task["id"])["state"] == "merged"


@pytest.mark.usefixtures("a_workflow")
def test_the_claim_holds_for_the_whole_wait(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    task: dict,
    head: str,
    merge_pacing: SkippingPacing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    child = make_task(client, project["id"], "combined")
    monkeypatch.setattr(
        merge_finishes_children,
        "combined_by",
        lambda *_: [type("Combined", (), {"child_id": child["id"]})],
    )
    checks(github, head, RUNNING)
    body = body_of(client, task["id"])
    api = f"/api/tasks/{task['id']}"

    with waiting(client, task["id"], merge_pacing):
        refused(post(client, task["id"], body))
        refused(client.post(f"{api}/pull-request", json={"title": "again"}))
        refused(client.post(f"{api}/runs", json={"workflow_id": "go"}))
        refused(client.post(f"/api/tasks/{child['id']}/runs", json={"workflow_id": "go"}))
        checks(github, head, PASSED)

    assert merges(github) == 1


def test_an_agent_may_neither_skip_the_checks_nor_stop_a_wait(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, RUNNING)
    body = body_of(client, task["id"]) | {"skip_checks": True}
    api = f"/api/tasks/{task['id']}/merge"

    assert client.post(api, json=body, headers=AGENT).json()["reason"] == "agent_forbidden"
    with waiting(client, task["id"], merge_pacing):
        assert stop(client, task["id"], headers=AGENT).json()["reason"] == "agent_forbidden"
        checks(github, head, PASSED)

    assert merges(github) == 1


def test_a_task_that_took_the_id_of_the_waiting_one_is_not_merged(
    client: TestClient, github: FakeGitHub, task: dict, head: str, merge_pacing: SkippingPacing
) -> None:
    checks(github, head, RUNNING)

    def another_task_has_the_id() -> None:
        with Session(client.app.state.engine) as db:
            found = db.get(Task, task["id"])
            assert found is not None
            found.created_at += timedelta(days=1)
            db.add(found)
            db.commit()
        checks(github, head, PASSED)

    at(merge_pacing, 30, another_task_has_the_id)

    assert post(client, task["id"], body_of(client, task["id"])).status_code == 202

    assert merges(github) == 0
    assert progress(client, task["id"])["state"] == "none"  # nothing of it is shown of the new one


def test_merging_without_waiting_is_refused_as_any_press_is(
    client: TestClient, git: FakeGit, project: dict, task: dict
) -> None:
    body = body_of(client, task["id"]) | {"skip_checks": True}
    git.default_clashes[Path(project["working_dir"]), task["worktree_branch"]] = ["a.txt"]

    assert post(client, task["id"], body).status_code == 202

    assert progress(client, task["id"])["reason"] == "conflict"
