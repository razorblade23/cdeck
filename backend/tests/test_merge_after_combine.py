"""A Merge step after a Combine step (ADR-0042): the combined branch is what is merged, and a
Child Task left out holds the step back. A Merge step in a Child Run's own Workflow is Skipped.
"""

from pathlib import Path

import pytest
from creating_helpers import blocked_flow_items
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import wait_for_calls
from test_combine_steps import (
    BUILT,
    COMBINE,
    LINK,
    ended,
    go,
    step_of,
)
from test_delegate_steps import (
    CHILD,
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    delegating,
    hang,
)
from test_join_steps import settle
from test_run_cancelling import wait_for_supervisor_to_end
from test_sync import REPO
from track_helpers import assess, lanes
from workflow_helpers import write_workflow
from worktree_helpers import updated

pytestmark = [
    pytest.mark.usefixtures("no_ci_is_found_at_once"),
    pytest.mark.usefixtures("tracks_may_merge"),
]

MERGE = "  - {id: merge, type: merge}\n"


def allow_merging(client: TestClient, github: FakeGitHub, project: dict) -> None:
    github.add_repo(REPO)
    updated(client, project["id"], github_repo=REPO, merge_without_you=True)


def test_the_combined_branch_is_what_a_merge_step_merges(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, run = delegating(
        client,
        tmp_path,
        workflows,
        claude,
        after=LINK + COMBINE + MERGE,
        plan=blocked_flow_items(None, 0, 1),
    )
    allow_merging(client, github, project)
    go(client, run)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    combine, merge = step_of(done, "combine"), step_of(done, "merge")
    assert merge["state"] == "succeeded"
    assert merge["output"]["head"] == combine["output"]["tip"]
    assert [w[0] for w in github.writes] == ["create_ready_pull_request", "merge"]
    assert client.get(f"/api/tasks/{done['task_id']}").json()["column"] == "done"


def test_a_child_task_that_was_left_out_skips_the_merge_step_with_its_reason(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, run = delegating(
        client, tmp_path, workflows, claude, hang(), BUILT, after=LINK + COMBINE + MERGE
    )
    allow_merging(client, github, project)
    go(client, run)
    settle(client, run["id"], "at_join")
    wait_for_calls(claude, 2)  # the plan, then the first piece
    first, *_ = children_of(client, run)
    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    merge = step_of(done, "merge")
    assert merge["state"] == "skipped"
    assert "left out" in merge["skip_reason"]
    assert github.writes == []


def test_a_merge_step_in_a_child_runs_workflow_is_skipped(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, run = delegating(client, tmp_path, workflows, claude, after=LINK)
    allow_merging(client, github, project)
    write_workflow(workflows, "child", CHILD + MERGE)
    go(client, run)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    children = children_of(client, run)
    assert children
    for child in children:
        merge = step_of(child, "merge")
        assert merge["state"] == "skipped"
        assert "Child Run" in merge["skip_reason"]
    assert github.writes == []


@pytest.mark.parametrize(
    ("assessed", "says"),
    [
        (None, None),
        (("technical", "large"), "is on the hold Track"),
        (("human", "small"), "is on the human Track"),
    ],
    ids=["untriaged-counts-as-its-parent", "on-hold", "human"],
)
def test_a_child_task_the_run_made_is_asked_for_its_track(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    assessed: tuple[str, str] | None,
    says: str | None,
) -> None:
    project, run = delegating(
        client,
        tmp_path,
        workflows,
        claude,
        after=LINK + COMBINE + MERGE,
        plan=blocked_flow_items(None, 0, 1),
    )
    allow_merging(client, github, project)
    lanes(client, project["id"])
    made: list[int] = []

    def assess_the_children() -> None:
        """During the push, after which the Tracks are asked again before the merge."""
        found = client.get(f"/api/projects/{project['id']}/tasks").json()
        for child in (t for t in found if t["parent_id"] == run["task_id"]):
            if assessed is None:
                response = client.delete(f"/api/tasks/{child['id']}/assessment")
            else:
                response = assess(client, child["id"], *assessed)
            assert response.status_code == 200, response.text
            made.append(child["id"])

    git.during_push = assess_the_children
    go(client, run)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    assert made
    merge = step_of(done, "merge")
    if says is None:
        assert merge["state"] == "succeeded", merge
        return
    assert merge["state"] == "skipped", merge
    assert says in merge["skip_reason"]
    assert "merge" not in [w[0] for w in github.writes]
