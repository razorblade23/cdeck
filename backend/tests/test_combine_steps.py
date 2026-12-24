"""A Combine step: cdeck merges the Completed Child Runs' branches onto the Parent Task's branch,
in the Parent Task's Worktree, once a Join has waited for them (ADR-0029).
"""

import time
from pathlib import Path

import pytest
import stand_in_claude
from creating_helpers import blocked_flow_items
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, get_run, retry_run, wait_for_calls
from sqlmodel import Session, select
from step_context import StepContext
from test_creating_task_validation import CREATE, GATE, HEAD, PLAN
from test_delegate_steps import (
    SUMMARY,
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    delegating,
    hang,
)
from test_delegate_validation import DELEGATE, entry_of
from test_gate_steps import answer
from test_join_steps import settle
from test_run_cancelling import wait_for_supervisor_to_end
from test_start import started
from test_start_concurrency import Meanwhile
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.board.turns import turn_to_open
from cdeck.workflows.branch_merging import COMBINE_KIND
from cdeck.workflows.models import Run, Step

LINK = "  - {id: wait, type: join, delegate: hand}\n"
COMBINE = "  - {id: combine, type: combine, join: wait}\n"


def test_a_combine_step_after_the_join_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = entry_of(
        client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE + LINK + COMBINE
    )

    assert "combine" not in (entry["unusable_reason"] or "")


def test_a_later_step_may_read_what_a_combine_step_made(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    report = (
        "  - id: report\n    type: gate\n"
        '    message: "{{ combine.combined }} on {{ combine.branch }} at {{ combine.tip }}"\n'
        "    answers: [done]\n"
    )

    entry = entry_of(
        client,
        tmp_path,
        workflows,
        HEAD + PLAN + GATE + CREATE + DELEGATE + LINK + COMBINE + report,
    )

    assert "combine" not in (entry["unusable_reason"] or "")


@pytest.mark.parametrize(
    "text",
    [
        # `join` is required.
        HEAD + PLAN + GATE + CREATE + DELEGATE + LINK + "  - {id: combine, type: combine}\n",
        # It must name a Join step, and one that is there.
        HEAD + PLAN + GATE + CREATE + DELEGATE + LINK + COMBINE.replace("join: wait", "join: nope"),
        HEAD + PLAN + GATE + CREATE + DELEGATE + LINK + COMBINE.replace("join: wait", "join: hand"),
        HEAD
        + PLAN
        + GATE
        + CREATE
        + DELEGATE
        + LINK
        + COMBINE.replace("join: wait", "join: combine"),
        # The Join must come before it.
        HEAD + PLAN + GATE + CREATE + DELEGATE + COMBINE + LINK,
        # And on every path: not only on one branch of a Condition.
        HEAD
        + PLAN
        + GATE
        + CREATE
        + DELEGATE
        + "  - id: split\n    type: condition\n    value: ok.answer\n    cases:\n      go:\n"
        + "        - {id: wait, type: join, delegate: hand}\n    otherwise: []\n"
        + COMBINE,
    ],
)
def test_a_combine_step_without_a_join_before_it_on_every_path_is_invalid(
    client: TestClient, tmp_path: Path, workflows: Path, text: str
) -> None:
    entry = entry_of(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert "join" in entry["unusable_reason"]


def test_the_workflow_schema_knows_the_combine_step(client: TestClient) -> None:
    schema = client.get("/api/workflow-schema").json()

    assert "combine" in schema["$defs"]["step"]["properties"]["type"]["enum"]
    assert schema["$defs"]["combine"]["required"] == ["join"]


BUILT = {"lines": [stand_in_claude.init(), stand_in_claude.result(SUMMARY)]}
LOOK = """\
version: 1
projects: [mine]
steps:
  - id: look
    type: agent
    changes_files: false
    prompt: Look.
"""


def combining(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    *children: dict,
    plan: list | None = None,
) -> dict:
    """The Parent Run that delegates and joins and then combines, At its first Gate."""
    _, run = delegating(
        client, tmp_path, workflows, claude, *children, after=LINK + COMBINE, plan=plan
    )
    return run


def tips_of_children(client: TestClient, git: FakeGit, tmp_path: Path, run: dict) -> list[str]:
    """Where each Child Run's branch is, in list order."""
    branches = git.branches_of(tmp_path)
    return [branches[branch_of_task(client, c["task_id"])] for c in children_of(client, run)]


def go(client: TestClient, run: dict) -> None:
    assert answer(client, run["id"], "go").status_code == 200


def ended(client: TestClient, run_id: int, timeout: float = 60) -> dict:
    """The Run once it has Completed, Failed or been Cancelled, the observer having looked."""
    deadline = time.monotonic() + timeout
    while True:
        client.app.state.runs.look()
        run = get_run(client, run_id)
        if run["state"] in ("completed", "failed", "cancelled"):
            return run
        assert time.monotonic() < deadline, f"The Run did not end: {run}"
        time.sleep(0.05)


def step_of(run: dict, key: str) -> dict:
    return next(s for s in run["steps"] if s["key"] == key)


def branch_of_task(client: TestClient, task_id: int) -> str:
    return client.get(f"/api/tasks/{task_id}").json()["worktree_branch"]


def end_commit_of(client: TestClient, run_id: int) -> str | None:
    with Session(client.app.state.engine) as db:
        return db.get(Run, run_id).end_commit


def listed_as_combined(client: TestClient, run: dict, *indexes: int) -> list[dict]:
    """What the step lists of the children at these places in the list."""
    children = children_of(client, run)
    return [
        {
            "index": n,
            "task_id": children[n]["task_id"],
            "task_number": children[n]["task_number"],
            "run_id": children[n]["id"],
            "issue_number": children[n]["issue_number"],
            "title": children[n]["task_title"],
            "commit": end_commit_of(client, children[n]["id"]),
        }
        for n in indexes
    ]


def test_a_chain_of_children_is_combined_by_fast_forwarding_the_parents_branch_to_the_last_tip(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude, plan=blocked_flow_items(None, 0, 1))
    go(client, run)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    combine = step_of(done, "combine")
    assert (combine["type"], combine["state"]) == ("combine", "succeeded")
    branches = git.branches_of(tmp_path)
    parent_branch = branch_of_task(client, done["task_id"])
    assert combine["output"] == {
        "combined": listed_as_combined(client, done, 0, 1, 2),
        "left_out": [],
        "branch": parent_branch,
        "tip": branches[parent_branch],
        "resolved": [],
    }
    # Only the last tip was merged: the others are in its history.
    tips = tips_of_children(client, git, tmp_path, done)
    assert [commit for _, commit in git.merged] == [tips[2]]
    assert git.branch_contains(str(tmp_path), parent_branch, tips[0])
    # No Agent was started for it: the plan, then the three children.
    assert len(stand_in_claude.calls(claude)) == 4


def test_an_unstacked_set_is_combined_in_list_order_merging_only_tips_no_other_tip_holds(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    # The first piece is built on by the third, so the third's tip holds it.
    run = combining(client, tmp_path, workflows, claude, plan=blocked_flow_items(None, None, 0))
    go(client, run)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    tips = tips_of_children(client, git, tmp_path, done)
    assert [c["index"] for c in step_of(done, "combine")["output"]["combined"]] == [0, 1, 2]
    parent = client.get(f"/api/tasks/{done['task_id']}").json()
    assert [commit for _, commit in git.merged] == [tips[1], tips[2]]
    assert {worktree for worktree, _ in git.merged} == {parent["worktree_path"]}
    for tip in tips:
        assert git.branch_contains(str(tmp_path), parent["worktree_branch"], tip)


def test_the_step_takes_no_place_under_the_cap_of_one_agent_step(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, run = delegating(
        client,
        tmp_path,
        workflows,
        claude,
        BUILT,
        BUILT,
        BUILT,
        hang(),
        after=LINK + COMBINE,
    )
    session_host.open(run["task_id"])  # holds the step back until the cap is taken
    go(client, run)
    settle(client, run["id"], "queued")
    other = make_task(client, project["id"], "other")
    write_workflow(workflows, "look", LOOK)
    taken = dispatched(client, other["id"], "look")
    deadline = time.monotonic() + 30
    while get_run(client, taken["id"])["state"] != "running":
        client.app.state.runs.look()
        assert time.monotonic() < deadline
        time.sleep(0.05)

    session_host.end(run["task_id"])
    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    assert get_run(client, taken["id"])["state"] == "running"  # still holding the one place
    assert done["queued_for"] is None


def test_a_parent_task_without_a_worktree_gets_one_made_for_the_step(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    assert client.get(f"/api/tasks/{run['task_id']}").json()["worktree_path"] is None
    go(client, run)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    parent = client.get(f"/api/tasks/{run['task_id']}").json()
    assert parent["worktree_path"] is not None
    assert step_of(done, "combine")["output"]["branch"] == parent["worktree_branch"]
    # From the default branch, as any Task's is, and now holding every child's work.
    assert git.worktrees[Path(parent["worktree_path"]).resolve()][1] == parent["worktree_branch"]
    for tip in tips_of_children(client, git, tmp_path, done):
        assert git.branch_contains(str(tmp_path), parent["worktree_branch"], tip)


def test_a_parent_task_with_a_worktree_keeps_the_commits_already_on_its_branch(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    path = Path(started(client, run["task_id"])["worktree_path"])
    session_host.end(run["task_id"])
    git.commit(path)  # the user's own commit
    own = git.head_of(path)
    go(client, run)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    branch = step_of(done, "combine")["output"]["branch"]
    assert branch == git.branch_of(path)
    assert git.branch_contains(str(tmp_path), branch, own)
    for tip in tips_of_children(client, git, tmp_path, done):
        assert git.branch_contains(str(tmp_path), branch, tip)


@pytest.mark.parametrize("holder", ["session", "worktree"])
def test_the_step_waits_like_a_file_changing_agent_step_until_nothing_holds_it(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    holder: str,
) -> None:
    project, run = delegating(client, tmp_path, workflows, claude, after=LINK + COMBINE)
    session_host.open(run["task_id"])  # holds the step back until the children are done
    go(client, run)
    waiting = settle(client, run["id"], "queued")
    assert waiting["queued_for"] == "session"
    turn = turn_to_open(project["id"])
    if holder == "worktree":
        turn.acquire()  # a Worktree is being made or removed in the Project
        session_host.end(run["task_id"])
        while get_run(client, run["id"])["queued_for"] != "worktree":
            client.app.state.runs.look()
            time.sleep(0.02)
    try:
        for _ in range(3):
            client.app.state.runs.look()
        held = get_run(client, run["id"])
        assert (held["state"], held["queued_for"]) == ("queued", holder)
        assert step_of(held, "combine")["state"] == "running"
    finally:
        if holder == "session":
            session_host.end(run["task_id"])
        else:
            turn.release()

    done = ended(client, run["id"])
    assert done["state"] == "completed", done
    assert done["queued_for"] is None


def test_with_parallel_sessions_off_the_step_fails(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, run = delegating(client, tmp_path, workflows, claude, after=LINK + COMBINE)
    session_host.open(run["task_id"])
    go(client, run)
    settle(client, run["id"], "queued")

    updated(client, project["id"], parallel_sessions=False)
    failed = ended(client, run["id"])

    assert failed["state"] == "failed"
    combine = step_of(failed, "combine")
    assert (combine["state"], combine["failure_reason"]) == ("failed", "parallel_sessions_off")
    assert client.get(f"/api/tasks/{run['task_id']}").json()["worktree_path"] is None


def test_when_the_branch_already_holds_every_tip_the_step_completes_with_nothing_merged(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    path = Path(started(client, run["task_id"])["worktree_path"])  # a Session holds the step
    go(client, run)
    waiting = settle(client, run["id"], "queued")
    assert waiting["queued_for"] == "session"
    git.merge_commits(str(path), tips_of_children(client, git, tmp_path, waiting))  # by hand
    merged_by_hand = list(git.merged)
    session_host.end(run["task_id"])

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    assert git.merged == merged_by_hand
    output = step_of(done, "combine")["output"]
    assert output["combined"] == listed_as_combined(client, done, 0, 1, 2)
    assert output["tip"] == git.head_of(path)


def hold_by_a_session(
    client: TestClient, session_host: FakeSessionHost, run: dict
) -> tuple[Path, dict]:
    """The Parent Task's Worktree made, and the step waiting for its Session to end."""
    path = Path(started(client, run["task_id"])["worktree_path"])
    go(client, run)
    return path, settle(client, run["id"], "queued")


def test_a_conflict_fails_the_step_naming_both_branches_and_the_files_and_changes_nothing(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    path, waiting = hold_by_a_session(client, session_host, run)
    parent_branch = git.branch_of(path)
    tips = tips_of_children(client, git, tmp_path, waiting)
    git.conflicts[tips[1]] = ["a.txt", "b/c.txt"]
    before = git.branches_of(tmp_path)
    session_host.end(run["task_id"])

    failed = ended(client, run["id"])

    assert failed["state"] == "failed"
    combine = step_of(failed, "combine")
    assert (combine["state"], combine["failure_reason"]) == ("failed", "combine_conflict")
    detail = combine["failure_message"]
    child_branch = branch_of_task(client, children_of(client, failed)[1]["task_id"])
    for named in (parent_branch, child_branch, "a.txt", "b/c.txt"):
        assert named in detail
    assert git.branches_of(tmp_path) == before


def test_unfinished_work_in_the_worktree_fails_the_step_before_anything_is_merged(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    path, _ = hold_by_a_session(client, session_host, run)
    (path / "notes.txt").write_text("not yet committed")
    before = git.branches_of(tmp_path)
    session_host.end(run["task_id"])

    failed = ended(client, run["id"])

    combine = step_of(failed, "combine")
    assert (combine["state"], combine["failure_reason"]) == ("failed", "worktree_dirty")
    assert git.merged == []
    assert git.branches_of(tmp_path) == before
    assert (path / "notes.txt").read_text() == "not yet committed"


def test_a_retry_after_the_conflict_is_resolved_by_hand_completes_with_nothing_to_merge(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    path, waiting = hold_by_a_session(client, session_host, run)
    tips = tips_of_children(client, git, tmp_path, waiting)
    git.conflicts[tips[1]] = ["a.txt"]
    session_host.end(run["task_id"])
    failed = ended(client, run["id"])
    assert step_of(failed, "combine")["failure_reason"] == "combine_conflict"

    git.conflicts.clear()
    git.merge_commits(str(path), tips)  # resolved by hand on the Parent Task's branch
    merged_by_hand = list(git.merged)
    task = client.get(f"/api/tasks/{run['task_id']}").json()
    body = {"approved": approved_text(task["title"], task["body"])}
    retried = retry_run(client, run["id"], body)
    assert retried.status_code == 200, retried.text
    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    assert git.merged == merged_by_hand


def test_a_cancel_during_the_merge_waits_and_leaves_the_branch_merged_or_as_before(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    path, waiting = hold_by_a_session(client, session_host, run)
    tips = tips_of_children(client, git, tmp_path, waiting)
    before = git.head_of(path)
    cancelling = Meanwhile(lambda: client.post(f"/api/runs/{run['id']}/cancel"), held_back=True)
    git.during_merge = cancelling
    session_host.end(run["task_id"])

    ended(client, run["id"])

    answer = cancelling.response()
    holds = [git.branch_contains(str(tmp_path), git.branch_of(path), tip) for tip in tips]
    if answer.status_code == 200:
        assert all(holds) or (git.head_of(path) == before and not any(holds))
    else:  # it waited for the merge, with which the Run was Completed
        assert (answer.status_code, answer.json()["reason"]) == (409, "run_finished")
        assert all(holds)


REPORT = (
    "  - id: report\n    type: gate\n"
    '    message: "{{ combine.combined }} / {{ combine.left_out }}"\n'
    "    answers: [done]\n"
)


def combining_with_a_cancelled_first_child(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    after: str = "",
) -> dict:
    _, run = delegating(
        client,
        tmp_path,
        workflows,
        claude,
        hang(),
        BUILT,
        after=LINK + COMBINE + after,
    )
    go(client, run)
    settle(client, run["id"], "at_join")
    wait_for_calls(claude, 2)  # the plan, then the first piece
    first, *_ = children_of(client, run)
    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    return run


def test_a_cancelled_child_is_left_out_and_listed_in_the_shape_of_a_combined_one(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining_with_a_cancelled_first_child(client, tmp_path, workflows, claude)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    output = step_of(done, "combine")["output"]
    assert output["combined"] == listed_as_combined(client, done, 1, 2)
    [left_out] = listed_as_combined(client, done, 0)
    assert output["left_out"] == [{k: v for k, v in left_out.items() if k != "commit"}]
    tips = tips_of_children(client, git, tmp_path, done)
    assert [commit for _, commit in git.merged] == tips[1:]


def test_a_later_step_can_use_what_was_combined_and_what_was_left_out(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining_with_a_cancelled_first_child(client, tmp_path, workflows, claude, after=REPORT)

    at_report = settle(client, run["id"], "at_gate")

    combined, left_out = at_report["gate"]["message"].split(" / ")
    first, *rest = children_of(client, at_report)
    assert first["task_title"] in left_out
    assert first["task_title"] not in combined
    for child in rest:
        assert child["task_title"] in combined


def test_a_child_whose_branch_moved_on_is_combined_at_the_commit_it_completed_with(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    hold_by_a_session(client, session_host, run)
    completed_with = tips_of_children(client, git, tmp_path, run)
    last = Path(
        client.get(f"/api/tasks/{children_of(client, run)[2]['task_id']}").json()["worktree_path"]
    )
    git.commit(last)  # the branch moves on
    assert tips_of_children(client, git, tmp_path, run)[2] != completed_with[2]
    session_host.end(run["task_id"])

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    assert [commit for _, commit in git.merged] == completed_with
    parent_branch = branch_of_task(client, done["task_id"])
    assert not git.branch_contains(
        str(tmp_path), parent_branch, tips_of_children(client, git, tmp_path, done)[2]
    )


def test_a_tip_is_dropped_only_if_another_completed_tip_holds_it_not_a_branch_that_moved_on(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    hold_by_a_session(client, session_host, run)
    completed_with = tips_of_children(client, git, tmp_path, run)
    first, second, _ = children_of(client, run)
    # The first child's branch moves on to include the second's: a fork, not a chain.
    git.merge_branch_into(
        tmp_path,
        branch_of_task(client, first["task_id"]),
        branch_of_task(client, second["task_id"]),
    )
    session_host.end(run["task_id"])

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    assert [commit for _, commit in git.merged] == completed_with


def test_a_child_whose_run_is_gone_is_left_out_with_only_its_place(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    hold_by_a_session(client, session_host, run)
    tips = tips_of_children(client, git, tmp_path, run)
    first = children_of(client, run)[0]
    assert client.delete(f"/api/tasks/{first['task_id']}").status_code == 204
    session_host.end(run["task_id"])

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    output = step_of(done, "combine")["output"]
    assert output["left_out"] == [
        {
            "index": 0,
            "task_id": None,
            "task_number": None,
            "run_id": None,
            "issue_number": None,
            "title": None,
        }
    ]
    assert [c["index"] for c in output["combined"]] == [1, 2]
    assert [commit for _, commit in git.merged] == tips[1:]


def test_a_failed_rollback_fails_the_step_as_not_restored_not_as_a_conflict(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    hold_by_a_session(client, session_host, run)
    git.merge_failure_leaves_branch_unrestored = "abc123"
    session_host.end(run["task_id"])

    failed = ended(client, run["id"])

    step = step_of(failed, "combine")
    assert (failed["state"], step["failure_reason"]) == ("failed", "branch_not_restored")
    assert "abc123" in step["failure_message"]


def test_a_child_whose_completed_commit_is_no_longer_on_its_branch_fails_the_step(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude)
    hold_by_a_session(client, session_host, run)
    git.make_branch(tmp_path, branch_of_task(client, children_of(client, run)[1]["task_id"]))
    session_host.end(run["task_id"])

    failed = ended(client, run["id"])

    assert failed["state"] == "failed"
    assert step_of(failed, "combine")["failure_reason"] == "base_unavailable"
    assert git.merged == []


def test_a_combine_step_run_directly_merges_the_children_and_succeeds(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude, plan=blocked_flow_items(None, 0, 1))
    go(client, run)
    ctx = StepContext(client)
    deadline = time.monotonic() + 60
    with Session(client.app.state.engine) as db:
        row = db.get_one(Run, run["id"])
        while (
            step := db.exec(
                select(Step).where(Step.run_id == row.id, Step.key == "combine")
            ).first()
        ) is None:
            assert time.monotonic() < deadline, "The Run did not reach the Combine step"
            client.app.state.runs.look()  # until the children are in and the Join has passed
            time.sleep(0.05)
            db.rollback()

        changed = COMBINE_KIND.look(ctx, db, row, step)

    assert changed is True
    parent_branch = branch_of_task(client, run["task_id"])
    tip = git.branches_of(tmp_path)[parent_branch]
    # The stored output, without the numbers the API puts beside the ids.
    combined = [
        {key: value for key, value in child.items() if key != "task_number"}
        for child in listed_as_combined(client, run, 0, 1, 2)
    ]
    assert ctx.outcomes == [
        (
            "succeed",
            "combine",
            {
                "combined": combined,
                "left_out": [],
                "branch": parent_branch,
                "tip": tip,
                "resolved": [],
            },
        )
    ]
    tips = tips_of_children(client, git, tmp_path, run)
    assert [commit for _, commit in git.merged] == [tips[2]]
