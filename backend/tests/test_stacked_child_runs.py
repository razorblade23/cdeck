"""Child Runs as a stack of branches: a child waits for its blocker, builds on its branch tip, and
counts as Failed if it commits nothing (ADR-0024).
"""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import finished, get_run
from test_creating_issue_steps import blocked_flow_items
from test_delegate_steps import (
    SUMMARY,
    answer,
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    delegating,
    hang,
)
from test_join_steps import JOIN, output_of, settle
from test_run_cancelling import wait_for_supervisor_to_end
from test_sync import REPO

BUILT = {"lines": [stand_in_claude.init(), stand_in_claude.result(SUMMARY)]}
BROKEN = {"lines": [stand_in_claude.init()], "exit_code": 1}
# The second piece builds on the first; the third builds on nothing.
STACKED = blocked_flow_items(None, 0, None)


def begin(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path, *calls
) -> dict:
    """The Parent Run, whose Child Runs have just been begun, on the stacked list."""
    _, run = delegating(client, github, tmp_path, workflows, claude, *calls, plan=STACKED)
    assert answer(client, run["id"], "go").status_code == 200
    return finished(client, run["id"])


def tip_of(git: FakeGit, tmp_path: Path, branch: str) -> str:
    return git.branches_of(tmp_path)[branch]


def test_a_child_waits_for_its_blocker_and_holds_up_no_other_run(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    # The first piece fails, so the second, which builds on it, cannot start.
    parent = begin(client, github, tmp_path, workflows, claude, BROKEN, BUILT)
    first, second, third = children_of(client, parent)

    assert second["queued_for"] == "blocker"
    assert finished(client, first["id"], timeout=60)["state"] == "failed"
    assert finished(client, third["id"], timeout=60)["state"] == "completed"
    second = get_run(client, second["id"])
    assert (second["state"], second["queued_for"]) == ("queued", "blocker")
    assert second["blocked_by_run_id"] == first["id"]
    assert (first["blocked_by_run_id"], third["blocked_by_run_id"]) == (None, None)
    # Only the first and the third piece were ever worked on.
    assert len(stand_in_claude.calls(claude)) == 3  # the plan, then those two
    assert len(children_of(client, parent)) == 3


def test_a_stacked_child_gets_its_worktree_from_its_blockers_tip_and_the_base_is_recorded(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    parent = begin(client, github, tmp_path, workflows, claude)

    done = [finished(client, c["id"], timeout=60) for c in children_of(client, parent)]

    assert [c["state"] for c in done] == ["completed"] * 3
    first, second, third = git.added
    # No blocker: the default branch, as every Task does. The stacked one: where the first ended.
    assert first.base == third.base == git.default_base(str(tmp_path))
    assert second.base == tip_of(git, tmp_path, first.branch)
    assert second.base != first.base
    assert [c["base"] for c in done] == [None, second.base, None]
    # The Agent's own commit is on top of that base, and cdeck made none.
    assert tip_of(git, tmp_path, second.branch) != second.base


@pytest.mark.parametrize("change", ["deleted", "reset"])
def test_a_stacked_child_fails_with_no_fallback_if_its_blockers_branch_is_gone_or_lost_its_tip(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    change: str,
) -> None:
    parent = begin(client, github, tmp_path, workflows, claude)
    first, second, _ = children_of(client, parent)
    session_host.open(second["task_id"])  # holds the second back until the branch is changed
    assert finished(client, first["id"], timeout=60)["state"] == "completed"
    branch = git.added[0].branch
    if change == "deleted":
        git.delete_branch(tmp_path, branch)
    else:
        git.make_branch(tmp_path, branch)  # back to the default branch's commit
    session_host.end(second["task_id"])

    failed = finished(client, second["id"], timeout=60)

    assert failed["state"] == "failed"
    [step] = [s for s in failed["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "base_unavailable"
    assert branch in step["failure_message"]
    assert failed["base"] is None
    # No Worktree was made for it, from the default branch or any other.
    assert all(not w.branch.startswith(f"cdeck/{second['task_id']}-") for w in git.added)


def test_a_child_that_completes_with_nothing_ahead_of_the_default_branch_fails(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    git.commits_on_add = False  # the Agent commits nothing
    parent = begin(client, github, tmp_path, workflows, claude)
    first = children_of(client, parent)[0]

    failed = finished(client, first["id"], timeout=60)

    assert failed["state"] == "failed"
    [step] = [s for s in failed["steps"] if s["state"] == "failed"]
    assert (step["key"], step["failure_reason"]) == ("build", "nothing_committed")
    assert "commit" in step["failure_message"]
    assert git.pushed == []


def test_a_stacked_child_that_adds_nothing_to_its_blockers_branch_fails(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    parent = begin(client, github, tmp_path, workflows, claude)
    first, second, _ = children_of(client, parent)
    session_host.open(second["task_id"])
    assert finished(client, first["id"], timeout=60)["state"] == "completed"
    git.commits_on_add = False  # it inherits its blocker's commit, which is not its own work
    session_host.end(second["task_id"])

    failed = finished(client, second["id"], timeout=60)

    assert failed["state"] == "failed"
    [step] = [s for s in failed["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "nothing_committed"
    [made] = [w for w in git.added if w.branch.startswith(f"cdeck/{second['task_id']}-")]
    assert failed["base"] == made.base == tip_of(git, tmp_path, git.added[0].branch)


def chain(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> tuple[dict, list[dict]]:
    """A Parent Run At a Join over a chain: the first piece hangs, the second builds on it and the
    third on the second.
    """
    _, run = delegating(
        client,
        github,
        tmp_path,
        workflows,
        claude,
        hang(),
        BUILT,
        BUILT,
        after=JOIN,
        plan=blocked_flow_items(None, 0, 1),
    )
    assert answer(client, run["id"], "go").status_code == 200
    settle(client, run["id"], "at_join")
    return run, children_of(client, run)


def test_cancelling_a_blocker_cancels_the_children_stacked_on_it_down_the_chain_and_the_join_ends(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, second, third) = chain(client, github, tmp_path, workflows, claude)
    assert get_run(client, third["id"])["queued_for"] == "blocker"

    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    at_gate = settle(client, run["id"], "at_gate")

    done = [get_run(client, c["id"]) for c in (first, second, third)]
    assert [c["state"] for c in done] == ["cancelled"] * 3
    assert [c["cancelled_by"] for c in done] == ["user", "blocker_cancelled", "blocker_cancelled"]
    assert output_of(at_gate, "wait")["outcome"] == "some_cancelled"
    assert len(stand_in_claude.calls(claude)) == 2  # the plan, then the first piece only
    # What cdeck did for the blocker's sake is no news beside it.
    needing = client.get("/api/desk").json()["needs_you"]
    assert [r["run_id"] for r in needing if r["run_id"] in (second["id"], third["id"])] == []


def test_deleting_a_waiting_blockers_task_cancels_the_child_stacked_on_it_too(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run, (first, second, third) = chain(client, github, tmp_path, workflows, claude)

    # The first piece is running, so its Task can't go; the second waits, and its Task can.
    deleted = client.delete(f"/api/tasks/{second['task_id']}")
    assert deleted.status_code == 204, deleted.text

    assert get_run(client, third["id"])["state"] == "cancelled"
    assert get_run(client, third["id"])["cancelled_by"] == "blocker_cancelled"
    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait")["outcome"] == "some_cancelled"


def test_a_failed_blocker_still_holds_its_child_which_is_not_cancelled(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    parent = begin(client, github, tmp_path, workflows, claude, BROKEN, BUILT)
    first, second, _ = children_of(client, parent)

    assert finished(client, first["id"], timeout=60)["state"] == "failed"

    second = get_run(client, second["id"])
    assert (second["state"], second["cancelled_by"]) == ("queued", None)


def test_a_stacked_child_whose_issue_is_edited_while_it_waits_notes_it_when_it_begins(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    parent = begin(client, github, tmp_path, workflows, claude, BUILT, BUILT, BUILT)
    first, second, third = children_of(client, parent)
    assert second["queued_for"] == "blocker"
    assert second["issue_edit_note"] is None
    github.edit_issue(REPO, second["issue_number"], body="Changed while it waited.")

    for child in (first, second, third):
        finished(client, child["id"], timeout=60)

    notes = [get_run(client, c["id"])["issue_edit_note"] for c in (first, second, third)]
    assert notes[0] is None and notes[2] is None
    assert "edited after cdeck wrote it" in notes[1]
