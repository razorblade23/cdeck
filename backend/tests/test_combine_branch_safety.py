# ruff: noqa: F811  (the `parent` fixture is imported, and the tests take it by name)
"""A Combine step that an Agent resolves Conflicts for keeps the Parent Task's branch safe: through
Cancel in any way, a restart of cdeck, commits of the user's and files no Agent may write
(ADR-0038).
"""

from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import retry_run
from test_combine_resolutions import (  # noqa: F401  (`parent` is a fixture)
    GATE,
    Parent,
    at_the_gate,
    parent,
    resolving,
    until,
)
from test_combine_steps import step_of
from test_delegate_steps import children_commit  # noqa: F401  (an autouse fixture)
from test_gate_steps import answer
from test_join_steps import settle
from test_run_cancelling import wait_for_supervisor_to_end
from test_run_restarts import restarted
from test_start import start, started

HANGING = resolving("a.txt", lines=[stand_in_claude.init()], hang=True)


def attempt_running(parent: Parent) -> bool:
    parent.client.app.state.runs.look()
    attempts = step_of(parent.run, "combine")["attempts"]
    return any(a["state"] == "running" for a in attempts)


def cancel(client: TestClient, parent: Parent) -> None:
    assert client.post(f"/api/runs/{parent.id}/cancel").status_code == 200


def hanging(client: TestClient, parent: Parent) -> None:
    """An Agent at work on a Conflict, with a merge made before it."""
    parent.begin(HANGING)
    parent.conflict(1, "a.txt")
    parent.release()
    until(lambda: attempt_running(parent))
    assert parent.head != parent.start


def test_a_cancel_while_the_agent_runs_puts_the_branch_back_once_it_has_stopped(
    client: TestClient, parent: Parent
) -> None:
    hanging(client, parent)

    cancel(client, parent)

    # Until the Agent has stopped and the branch is back, no Session may open on the Task.
    refusal = start(client, parent.task_id)
    assert refusal.status_code != 200 and "stopping" in refusal.text
    wait_for_supervisor_to_end(client)
    client.app.state.runs.look()
    assert parent.head == parent.start
    assert parent.git.unfinished_work(str(parent.path)) is None
    assert parent.git.merging == set()
    started(client, parent.task_id)


def test_the_task_reaching_done_while_the_agent_runs_puts_the_branch_back_before_the_worktree_goes(
    client: TestClient, parent: Parent
) -> None:
    hanging(client, parent)

    for task_id in (*(c["task_id"] for c in parent.children), parent.task_id):
        moved(client, task_id, "done")

    assert parent.run["cancelled_by"] == "task_done"
    task = client.get(f"/api/tasks/{parent.task_id}").json()
    assert task["worktree_path"] is not None and parent.path.exists()  # not removed yet
    wait_for_supervisor_to_end(client)
    client.app.state.runs.look()

    assert parent.git.branches_of(parent.tmp_path)[parent.branch] == parent.start
    assert client.get(f"/api/tasks/{parent.task_id}").json()["worktree_path"] is None


def test_a_run_cancelled_by_its_parent_while_the_step_waits_puts_the_branch_back(
    client: TestClient, parent: Parent
) -> None:
    parent.begin()
    parent.conflict(2, "a.txt")
    runs = client.app.state.runs
    runs._agent_step_limit = 0
    parent.release()
    until(lambda: (runs.look(), parent.run["queued_for"])[1] == "cap")
    assert parent.head != parent.start

    with_session = parent.git.branches_of(parent.tmp_path)[parent.branch]
    assert with_session != parent.start
    for task_id in (*(c["task_id"] for c in parent.children), parent.task_id):
        moved(client, task_id, "done")
    runs.look()

    assert parent.git.branches_of(parent.tmp_path)[parent.branch] == parent.start


def test_a_retry_waits_for_the_branch_to_be_put_back(client: TestClient, parent: Parent) -> None:
    hanging(client, parent)
    cancel(client, parent)

    response = retry_run(client, parent.id)

    assert response.status_code == 409, response.text


# --- a restart of cdeck ------------------------------------------------------------------------


def test_a_restart_after_a_cancel_with_the_agent_still_stopping_puts_the_branch_back(
    client: TestClient,
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    push_sender: FakePushSender,
) -> None:
    hanging(client, parent)
    cancel(client, parent)

    with restarted(tmp_path, database_file, github, parent.git, push_sender) as again:
        wait_for_supervisor_to_end(again)
        again.app.state.runs.look()

        assert parent.git.branches_of(tmp_path)[parent.branch] == parent.start
        assert parent.git.merging == set()
        assert again.get(f"/api/runs/{parent.id}").json()["state"] == "cancelled"


def test_a_restart_while_the_agent_runs_leaves_the_cancel_to_put_the_branch_back(
    client: TestClient,
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    push_sender: FakePushSender,
) -> None:
    hanging(client, parent)

    with restarted(tmp_path, database_file, github, parent.git, push_sender) as again:
        assert again.post(f"/api/runs/{parent.id}/cancel").status_code == 200
        wait_for_supervisor_to_end(again)
        again.app.state.runs.look()

        assert parent.git.branches_of(tmp_path)[parent.branch] == parent.start
        assert parent.git.merging == set()


def test_a_restart_at_the_gate_changes_nothing(
    client: TestClient,
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    push_sender: FakePushSender,
) -> None:
    at_the_gate(parent)

    with restarted(tmp_path, database_file, github, parent.git, push_sender) as again:
        again.app.state.runs.look()
        assert again.get(f"/api/runs/{parent.id}").json()["state"] == "at_gate"
        assert answer(again, parent.id, "no").status_code == 200

    assert parent.git.branches_of(tmp_path)[parent.branch] == parent.start


def crash_once(client: TestClient, parent: Parent, name: str, crash: Exception) -> None:
    """Have the method of the Runs stop with the exception, once, as cdeck going down would."""
    runs = client.app.state.runs
    real = getattr(runs, name)

    def stopped(*args, **kwargs):
        setattr(runs, name, real)
        raise crash

    setattr(runs, name, stopped)


def look_once(client: TestClient) -> None:
    client.app.state.runs.look()  # which logs what a crash raised


def test_a_restart_between_a_merge_and_its_record_carries_on_from_the_merge(
    client: TestClient,
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    push_sender: FakePushSender,
) -> None:
    parent.begin(resolving("a.txt"))
    parent.conflict(2, "a.txt")
    parent.git.crash_after_merge = RuntimeError("cdeck went down")
    parent.release()
    look_once(client)
    parent.git.crash_after_merge = None
    assert parent.head != parent.start  # the merge was made, and not recorded

    with restarted(tmp_path, database_file, github, parent.git, push_sender) as again:
        at_gate = settle(again, parent.id, "at_gate")

        assert at_gate["gate"]["step_key"] == GATE
        merged = [commit for _, commit in parent.git.merged]
        assert len(merged) == len(set(merged))  # nothing was merged twice
        assert answer(again, parent.id, "go").status_code == 200
        assert settle(again, parent.id, "completed")["state"] == "completed"


def test_a_commit_of_the_users_after_cdeck_went_down_is_told_from_its_merge(
    client: TestClient,
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    push_sender: FakePushSender,
) -> None:
    parent.begin(resolving("a.txt"))
    parent.conflict(2, "a.txt")
    parent.git.crash_after_merge = RuntimeError("cdeck went down")
    parent.release()
    look_once(client)
    parent.git.crash_after_merge = None
    parent.git.commit(parent.path)
    mine = parent.head

    with restarted(tmp_path, database_file, github, parent.git, push_sender) as again:
        failed = step_of(settle(again, parent.id, "failed"), "combine")

    assert failed["failure_reason"] == "branch_moved"
    assert parent.start in failed["failure_message"]
    assert parent.head == mine  # nothing was put back past it


def test_a_restart_with_a_merge_left_open_ends_that_merge(
    client: TestClient,
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    push_sender: FakePushSender,
) -> None:
    parent.begin(resolving("a.txt"))
    parent.conflict(1, "a.txt")
    crash_once(client, parent, "_start_attempt", RuntimeError("cdeck went down"))
    parent.release()
    look_once(client)
    assert parent.git.merging  # left open, and no Attempt was begun

    with restarted(tmp_path, database_file, github, parent.git, push_sender) as again:
        assert again.post(f"/api/runs/{parent.id}/cancel").status_code == 200

    assert parent.git.merging == set()
    assert parent.git.branches_of(tmp_path)[parent.branch] == parent.start


def test_a_restart_during_a_put_back_finds_it_done(
    client: TestClient,
    parent: Parent,
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    push_sender: FakePushSender,
) -> None:
    at_the_gate(parent)
    real = parent.git.put_back

    def put_back_then_stop(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("cdeck went down")

    parent.git.put_back = put_back_then_stop
    with pytest.raises(RuntimeError):
        client.post(f"/api/runs/{parent.id}/cancel")
    parent.git.put_back = real
    assert parent.head == parent.start  # git did it, and the database did not hear of it

    with restarted(tmp_path, database_file, github, parent.git, push_sender) as again:
        assert again.post(f"/api/runs/{parent.id}/cancel").status_code == 200

        run = again.get(f"/api/runs/{parent.id}").json()
        assert run["state"] == "cancelled"
        assert step_of(run, "combine")["failure_message"] is None


# --- protected files ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "paths",
    [
        pytest.param((".mcp.json",), id="alone"),
        pytest.param(("a.txt", ".claude/settings.json"), id="among others"),
        pytest.param(("b/.codex/config.toml",), id="nested"),
        pytest.param((".agents/skills/x.md",), id="agents"),
    ],
)
@pytest.mark.parametrize("earlier", [False, True])
def test_a_conflict_in_a_protected_file_runs_no_agent_and_puts_the_branch_back(
    client: TestClient, parent: Parent, paths: tuple[str, ...], earlier: bool
) -> None:
    parent.begin(resolving("a.txt"))
    if earlier:
        parent.conflict(0, "a.txt")
    parent.conflict(1 + earlier, *paths)

    combine = parent.failed()

    assert combine["failure_reason"] == "combine_conflict"
    for path in paths:
        if path != "a.txt":
            assert path in combine["failure_message"]
    assert "only you can resolve" in combine["failure_message"].lower().replace(
        "you can", "you can"
    )
    assert len(combine["attempts"]) == (1 if earlier else 0)
    assert parent.git.merging == set()


def test_a_protected_file_that_merges_cleanly_goes_through_beside_a_resolution(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(resolving("a.txt"))
    parent.conflict(1, "a.txt")
    parent.git.commit_folder(parent.tmp_path, ".claude")
    parent.git._files[parent.tips[1]] = {".claude/settings.json": b"{}"}

    at_gate = parent.settled("at_gate")

    assert step_of(at_gate, "combine")["state"] == "waiting"
    assert answer(client, parent.id, "go").status_code == 200


# --- the user's own commits --------------------------------------------------------------------


def test_no_with_a_commit_of_the_users_keeps_the_resolution_and_a_retry_takes_it_without_a_gate(
    client: TestClient, parent: Parent
) -> None:
    at_the_gate(parent)
    parent.git.commit(parent.path)
    mine = parent.head

    assert answer(client, parent.id, "no").status_code == 200

    failed = step_of(parent.run, "combine")
    assert parent.head == mine and parent.start in failed["failure_message"]
    assert "a Retry takes it without another Gate" in failed["failure_message"]

    assert retry_run(client, parent.id).status_code == 200
    done = settle(client, parent.id, "completed")
    combine = step_of(done, "combine")
    assert [r["files"] for r in combine["output"]["resolved"]] == [["a.txt"]]
    assert all(s["key"] != f"{GATE}:2" for s in done["steps"])


def test_a_resolution_no_gate_has_shown_gets_one_though_a_retry_finds_everything_merged(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(resolving("a.txt"), resolving("b.txt"))
    runs = client.app.state.runs
    parent.conflict(0, "a.txt")
    parent.conflict(1, "b.txt")
    parent.release()
    until(lambda: attempt_running(parent))

    def only_one_place_less() -> None:
        runs._agent_step_limit = 0  # the second Conflict has to wait

    parent.git.during_merge = only_one_place_less
    until(lambda: (runs.look(), parent.run["queued_for"])[1] == "cap")
    parent.git.commit(parent.path)  # in a Session, while the step waits
    mine = parent.head
    runs._agent_step_limit = 1

    failed = step_of(settle(client, parent.id, "failed"), "combine")
    assert failed["failure_reason"] == "branch_moved" and parent.head == mine
    assert "shows it At a Gate" in failed["failure_message"]

    parent.git.conflicts.pop(parent.tips[1])  # nothing left to resolve
    assert retry_run(client, parent.id).status_code == 200
    at_gate = settle(client, parent.id, "at_gate")

    assert at_gate["gate"]["step_key"] == f"{GATE}"
    assert "a.txt" in at_gate["gate"]["message"]


# --- the Worktree removed ----------------------------------------------------------------------


@pytest.mark.parametrize("ending", ["no", "cancel"])
def test_a_worktree_removed_at_the_gate_leaves_the_branch_and_says_so(
    client: TestClient, parent: Parent, ending: str
) -> None:
    import shutil

    at_the_gate(parent)
    resolved = parent.git.branches_of(parent.tmp_path)[parent.branch]
    shutil.rmtree(parent.path)

    if ending == "no":
        assert answer(client, parent.id, "no").status_code == 200
    else:
        cancel(client, parent)

    assert parent.git.branches_of(parent.tmp_path)[parent.branch] == resolved
    said = step_of(parent.run, "combine")["failure_message"]
    assert "removed" in said and parent.start in said


def test_a_put_back_that_fails_while_the_agent_was_stopping_is_the_reason_of_the_step(
    client: TestClient, parent: Parent
) -> None:
    hanging(client, parent)
    parent.git.put_back_fails = True
    cancel(client, parent)
    wait_for_supervisor_to_end(client)

    client.app.state.runs.look()

    combine = step_of(parent.run, "combine")
    assert combine["failure_reason"] == "branch_not_restored"
