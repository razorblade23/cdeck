"""A Child Run that builds on several Child Runs starts from the work of all of them (ADR-0037):
the branch starts at the first blocker's commit, the others are merged in with git, and the
Run's base is the commit after that.
"""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import dispatched, get_run, retry_run
from sqlmodel import Session
from test_creating_task_steps import CHILD, DELEGATING, answer, approve
from test_join_steps import JOIN, settle
from test_projects import make_project
from test_run_cancelling import wait_for_supervisor_to_end
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.workflows import run_blockers
from cdeck.workflows.models import Run

BUILT = {"lines": [stand_in_claude.init(), stand_in_claude.result({"summary": "built"})]}
BROKEN = {"lines": [stand_in_claude.init()], "exit_code": 1}
HANG = {"lines": [stand_in_claude.init()], "hang": True}
# Pieces 1 and 2 build on piece 0, and piece 3 on both.
DIAMOND = [None, 0, 0, [1, 2]]


def items_for(blockers: list) -> list[dict]:
    return [
        {
            "title": f"Piece {i}",
            "body": f"Do piece {i}.",
            **({} if b is None else {"blocked_by": b}),
        }
        for i, b in enumerate(blockers)
    ]


def begin(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    blockers: list,
    results: list[dict] | None = None,
    join: bool = False,
    delegate_extra: str = "",
) -> list[dict]:
    """The Child Runs, in list order, of a Parent Run whose Child Tasks have these blockers (an
    index, a list of them or None, for each) and whose Agent calls give these `results`. With
    `join`, the Parent waits At a Join, so it is still unfinished while a child is retried.
    `delegate_extra` is written into the Delegate step, such as its `resolve:`.
    """
    git.make_repository(tmp_path)
    git.agent_commits = True  # the Agent commits once it has begun, on top of what was merged
    project = make_project(client, tmp_path, "mine")
    updated(client, project["id"], parallel_sessions=True)
    task = make_task(client, project["id"], "the big one")
    write_workflow(workflows, "child", CHILD)
    delegating = DELEGATING.format(extra="").replace(
        "    approved_by: ok\n", "    approved_by: ok\n" + delegate_extra
    )
    write_workflow(workflows, "flow", delegating + (JOIN if join else ""))
    planned = stand_in_claude.result({"subtasks": items_for(blockers)})
    sequence = [{"lines": [stand_in_claude.init(), planned]}, *(results or [BUILT] * len(blockers))]
    stand_in_claude.script(claude, sequence=sequence)
    run = dispatched(client, task["id"], "flow")
    settle(client, run["id"], "at_gate")
    if join:
        assert answer(client, run["id"], "go").status_code == 200
        parent = settle(client, run["id"], "at_join")
    else:
        parent = approve(client, run)
        assert parent["state"] == "completed", parent
    return [get_run(client, c["run_id"]) for c in parent["children"]]


def stored(client: TestClient, run: dict) -> Run:
    with Session(client.app.state.engine) as db:
        found = db.get(Run, run["id"])
        assert found is not None
        db.expunge(found)
        return found


def branch_of(client: TestClient, run: dict) -> str:
    return client.get(f"/api/tasks/{run['task_id']}").json()["worktree_branch"]


def worktree_of(client: TestClient, run: dict) -> str:
    return client.get(f"/api/tasks/{run['task_id']}").json()["worktree_path"]


def merges_into(git: FakeGit, path: str) -> list[str]:
    return [commit for worktree, commit in git.merged if worktree == path]


def test_a_diamond_runs_to_the_end_and_the_last_piece_holds_both_sides(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, DIAMOND)

    done = [settle(client, c["id"], "completed") for c in children]

    top, left, right, last = (stored(client, c) for c in done)
    # Piece 3 started at the first blocker's commit, then merged in the second's.
    first_started = git.added[3].base
    assert first_started == left.end_commit
    assert merges_into(git, worktree_of(client, done[3])) == [right.end_commit]
    assert last.base not in (first_started, None)
    branch = git.branches_of(tmp_path)[branch_of(client, done[3])]
    assert branch != last.base  # the Agent's own commit is on top
    for held in (top, left, right):
        assert git.branch_contains(str(tmp_path), branch_of(client, done[3]), held.end_commit)
    assert [run_blockers_of(client, c) for c in done] == [[], [done[0]["id"]], [done[0]["id"]]] + [
        [done[1]["id"], done[2]["id"]]
    ]


def run_blockers_of(client: TestClient, run: dict) -> list[int]:
    with Session(client.app.state.engine) as db:
        return run_blockers.blockers_of(db, stored(client, run))


def test_a_blocker_another_blocker_holds_adds_nothing(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    # Piece 2 builds on pieces 1 and 0, and piece 1 builds on piece 0, so 1's branch holds 0's.
    children = begin(client, git, tmp_path, workflows, claude, [None, 0, [1, 0]])

    done = [settle(client, c["id"], "completed") for c in children]

    assert merges_into(git, worktree_of(client, done[2])) == []
    assert stored(client, done[2]).base == stored(client, done[1]).end_commit


def test_a_second_blocker_that_builds_on_the_first_is_fast_forwarded_to(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, 0, [0, 1]])

    done = [settle(client, c["id"], "completed") for c in children]

    # It starts at piece 0's commit and piece 1's holds that: a fast-forward, no merge commit.
    assert merges_into(git, worktree_of(client, done[2])) == [stored(client, done[1]).end_commit]
    assert git.branches_of(tmp_path)[branch_of(client, done[2])] != stored(client, done[2]).base


def test_a_blocker_whose_work_the_default_branch_holds_is_still_merged_in(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]])
    settle(client, children[0]["id"], "completed")
    session_host.open(children[2]["task_id"])  # holds the third back until the merge
    done = settle(client, children[1]["id"], "completed")
    git.merge_into_default(tmp_path, stored(client, done).end_commit or "")
    session_host.end(children[2]["task_id"])

    last = settle(client, children[2]["id"], "completed")

    assert merges_into(git, worktree_of(client, last)) == [stored(client, done).end_commit]
    assert stored(client, last).base != stored(client, children[0]).end_commit


def test_a_conflict_fails_the_child_naming_both_branches_and_files_and_leaves_its_worktree_clean(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]])
    settle(client, children[0]["id"], "completed")
    session_host.open(children[2]["task_id"])
    second = settle(client, children[1]["id"], "completed")
    git.conflicts[stored(client, second).end_commit or ""] = ["a.txt", "b/c.txt"]
    session_host.end(children[2]["task_id"])

    failed = settle(client, children[2]["id"], "failed")

    [step] = [s for s in failed["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "blockers_conflict"
    for named in (branch_of(client, children[2]), branch_of(client, second), "a.txt", "b/c.txt"):
        assert named in step["failure_message"]
    # Its Worktree stays, at the first blocker's commit, and nothing was merged.
    assert worktree_of(client, children[2]) is not None
    assert git.merged == []
    assert stored(client, failed).base == stored(client, children[0]).end_commit
    assert git.unfinished_work(worktree_of(client, children[2])) is None


def test_after_a_conflict_is_resolved_by_hand_a_retry_carries_on_and_the_merge_is_not_the_work(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]], join=True)
    settle(client, children[0]["id"], "completed")
    session_host.open(children[2]["task_id"])
    second = settle(client, children[1]["id"], "completed")
    ended = stored(client, second).end_commit or ""
    git.conflicts[ended] = ["a.txt"]
    session_host.end(children[2]["task_id"])
    failed = settle(client, children[2]["id"], "failed")
    path = worktree_of(client, failed)
    git.conflicts.clear()
    git.merge_commits(path, [ended])  # resolved by hand, in a Session on that Task
    by_hand = git.branches_of(tmp_path)[branch_of(client, failed)]

    assert get_run(client, failed["id"])["parent"]["state"] == "at_join"
    assert retry_run(client, failed["id"]).status_code == 200
    done = settle(client, failed["id"], "completed")

    assert git.merged == [(path, ended)]  # cdeck merged nothing itself
    assert stored(client, done).base == by_hand  # the user's merge is not the child's work
    assert git.branches_of(tmp_path)[branch_of(client, done)] != by_hand


def test_a_child_that_only_has_the_merge_to_show_commits_nothing(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]])
    settle(client, children[0]["id"], "completed")
    session_host.open(children[2]["task_id"])
    second = settle(client, children[1]["id"], "completed")
    git.agent_commits = False
    git.commits_on_add = False  # the Agent commits nothing of its own
    session_host.end(children[2]["task_id"])

    failed = settle(client, children[2]["id"], "failed")

    [step] = [s for s in failed["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "nothing_committed"
    assert merges_into(git, worktree_of(client, failed)) == [stored(client, second).end_commit]
    assert stored(client, failed).base == git.branches_of(tmp_path)[branch_of(client, failed)]


def test_unfinished_work_in_the_worktree_fails_the_child_before_anything_is_merged(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]])
    settle(client, children[0]["id"], "completed")
    session_host.open(children[2]["task_id"])
    settle(client, children[1]["id"], "completed")
    git.unchecked_failure = "disk on fire"
    session_host.end(children[2]["task_id"])

    failed = settle(client, children[2]["id"], "failed")

    [step] = [s for s in failed["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "worktree_dirty"
    assert git.merged == []


def test_a_branch_that_could_not_be_put_back_is_not_called_a_conflict(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]])
    settle(client, children[0]["id"], "completed")
    session_host.open(children[2]["task_id"])
    settle(client, children[1]["id"], "completed")
    git.merge_failure_leaves_branch_unrestored = "a" * 40
    session_host.end(children[2]["task_id"])

    failed = settle(client, children[2]["id"], "failed")

    [step] = [s for s in failed["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "branch_not_restored"


@pytest.mark.parametrize("cancelled", [0, 1])
def test_cancelling_any_blocker_cancels_the_child_that_builds_on_both(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    cancelled: int,
) -> None:
    results = [HANG if n == cancelled else BUILT for n in range(2)] + [BUILT]
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]], results)
    last = get_run(client, children[2]["id"])
    assert (last["state"], last["queued_for"]) == ("queued", "blocker")

    assert client.post(f"/api/runs/{children[cancelled]['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)

    gone = settle(client, children[2]["id"], "cancelled")
    assert gone["cancelled_by"] == "blocker_cancelled"


def test_a_failed_blocker_holds_the_child_until_it_is_retried_and_completes(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    results = [BUILT, BROKEN, BUILT, BUILT]
    children = begin(
        client, git, tmp_path, workflows, claude, [None, None, [0, 1]], results, join=True
    )
    settle(client, children[1]["id"], "failed")
    held = get_run(client, children[2]["id"])
    assert (held["state"], held["queued_for"]) == ("queued", "blocker")

    assert get_run(client, children[1]["id"])["parent"]["state"] == "at_join"
    assert retry_run(client, children[1]["id"]).status_code == 200
    done = settle(client, children[2]["id"], "completed")

    assert stored(client, done).base is not None
    assert len(merges_into(git, worktree_of(client, done))) == 1


def test_a_deleted_blocker_cancels_the_child_and_is_forgotten(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    results = [BUILT, HANG, BUILT]
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]], results)
    assert client.post(f"/api/runs/{children[1]['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    settle(client, children[1]["id"], "cancelled")
    assert client.delete(f"/api/tasks/{children[1]['task_id']}").status_code == 204

    gone = settle(client, children[2]["id"], "cancelled")

    assert gone["cancelled_by"] == "blocker_cancelled"
    assert run_blockers_of(client, children[2]) == [children[0]["id"]]  # not the deleted one


def test_a_restart_in_the_middle_of_the_merge_finds_it_done_and_sets_the_base_after_it(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [0, 1]])
    settle(client, children[0]["id"], "completed")
    session_host.open(children[2]["task_id"])
    second = settle(client, children[1]["id"], "completed")
    ended = stored(client, second).end_commit or ""
    git.crash_after_merge = RuntimeError("cdeck stopped")  # git merged; the database did not
    session_host.end(children[2]["task_id"])
    for _ in range(40):
        client.app.state.runs.look()
        if git.merged:
            break
    assert [commit for _, commit in git.merged] == [ended]
    assert stored(client, children[2]).base == stored(client, children[0]).end_commit
    assert get_run(client, children[2]["id"])["state"] in ("queued", "running")
    git.crash_after_merge = None

    done = settle(client, children[2]["id"], "completed")

    assert [commit for _, commit in git.merged] == [ended]  # not merged again
    assert stored(client, done).base not in (None, stored(client, children[0]).end_commit)
    assert git.branches_of(tmp_path)[branch_of(client, done)] != stored(client, done).base


def test_the_blockers_of_a_run_are_kept_in_order_and_go_with_the_run(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    children = begin(client, git, tmp_path, workflows, claude, [None, None, [1, 0]])
    for child in children:
        settle(client, child["id"], "completed")

    assert run_blockers_of(client, children[2]) == [children[1]["id"], children[0]["id"]]
    assert stored(client, children[2]).blocked_by_run_id == children[1]["id"]
    assert client.delete(f"/api/tasks/{children[2]['task_id']}").status_code == 204
    with Session(client.app.state.engine) as db:
        assert run_blockers.blockers_of(db, Run(id=children[2]["id"], task_id=1)) == []
