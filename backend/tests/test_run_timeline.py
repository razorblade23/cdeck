"""What the Run page's header and timeline read from `GET /api/runs/{id}`: the Project (for the
link to its Track picks), the Workflow's Gate count, and each Child Run's branch base and time.
"""

from pathlib import Path

import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run
from test_delegate_steps import children_commit, children_of  # noqa: F401
from test_projects import make_project
from test_stacked_child_runs import begin, tip_of
from test_tasks import make_task
from workflow_helpers import write_workflow

TWO_GATES = """\
version: 1
name: Two gates
projects: [{projects}]
steps:
  - id: first
    type: gate
    message: Go?
    answers: [go, no]
  - id: pick
    type: condition
    value: first.answer
    cases:
      go:
        - {{id: second, type: gate, message: Sure, answers: [yes]}}
    otherwise: []
"""


def test_a_run_reads_its_project_and_its_workflows_gate_count(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "two", TWO_GATES, projects="mine")
    task = make_task(client, project["id"])

    run = dispatched(client, task["id"], "two")

    assert run["project_id"] == project["id"]
    assert run["gate_count"] == 2
    assert get_run(client, run["id"])["gate_count"] == 2


def test_a_child_run_in_its_parents_list_reads_its_branch_base_and_time(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    parent = begin(client, github, tmp_path, workflows, claude)
    done = [finished(client, c["id"], timeout=60) for c in children_of(client, parent)]

    listed = get_run(client, parent["id"])["children"]

    first, second, third = git.added
    assert [c["base"] for c in listed] == [None, tip_of(git, tmp_path, first.branch), None]
    assert [c["run_id"] for c in listed] == [c["id"] for c in done]
    for child, full in zip(listed, done, strict=True):
        assert child["created_at"] == full["created_at"]
        assert child["finished_at"] == full["finished_at"]
        assert child["finished_at"] is not None
    assert stand_in_claude.calls(claude)  # the Agent ran; the fakes were in use
