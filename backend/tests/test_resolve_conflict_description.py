"""The Run you ask to resolve a Conflict (ADR-0068) did none of the Task's work: what reads the
Task's latest Run for the Pull request's description looks past it.
"""

from pathlib import Path

from fake_git import FakeGit
from fastapi.testclient import TestClient
from test_combine_steps import COMBINE, LINK, ended, go
from test_delegate_steps import (
    children_commit,  # noqa: F401  (an autouse fixture)
    delegating,
)
from test_merge_steps import task_of
from test_resolve_conflict import ran_by


def test_the_description_and_the_combined_child_tasks_are_as_without_the_run(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    git: FakeGit,
) -> None:
    project, run = delegating(client, tmp_path, workflows, claude, after=LINK + COMBINE)
    go(client, run)
    done = ended(client, run["id"])
    assert done["state"] == "completed", done
    before = client.get(f"/api/tasks/{done['task_id']}/merge").json()
    assert "Combined Child Tasks" in before["body"]
    branch = task_of(client, {"id": done["task_id"], "project_id": project["id"]})[
        "worktree_branch"
    ]
    git.default_clashes[(git._shared(project["working_dir"]), branch)] = ["a.txt"]

    answer = client.post(f"/api/tasks/{done['task_id']}/merge/resolve")

    assert answer.status_code == 201, answer.text
    ran_by(client, answer.json()["run_id"])
    assert client.get(f"/api/tasks/{done['task_id']}/merge").json()["body"] == before["body"]
