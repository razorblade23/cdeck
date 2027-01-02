"""What the Dispatch sheet shows before Dispatch, and what the Card says of a Task's Runs."""

from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import TRIAGE, TRIAGE_LOCAL, attempt_directory, dispatched, finished, models_given
from test_agent_step_runs import linked_task, succeeds
from test_projects import make_project
from test_sync import REPO
from test_tasks import make_task
from workflow_helpers import write_workflow

pytestmark = pytest.mark.usefixtures("tracks_may_merge")

NESTED = """\
version: 1
name: Nested
projects: [{projects}]
steps:
  - id: triage
    type: agent
    skill: mattpocock-skills:triage
    changes_files: false
    prompt: Triage it.
    output:
      type: object
      required: [outcome]
      properties:
        outcome: {{type: string, enum: [go, stop]}}
  - id: route
    type: condition
    value: triage.outcome
    cases:
      go:
        - id: ask
          type: gate
          message: Go?
          answers: [yes, no]
    otherwise:
      - id: tell
        type: notify
        message: Stopped
"""


def sheet(client: TestClient, task_id: int, workflow_id: str):
    return client.get(f"/api/tasks/{task_id}/workflows/{workflow_id}/sheet")


def test_the_sheet_gives_the_step_outline_with_a_conditions_branches(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "nested", NESTED, projects="mine")
    task = make_task(client, project["id"])

    response = sheet(client, task["id"], "nested")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["workflow_id"], body["name"]) == ("nested", "Nested")
    assert body["approved"] == {"title": task["title"], "body": "", "comments": [], "notes": []}
    leaf = {"branches": []}
    assert body["steps"] == [
        {"key": "triage", "type": "agent", "detail": "mattpocock-skills:triage", **leaf},
        {
            "key": "route",
            "type": "condition",
            "detail": "triage.outcome",
            "branches": [
                {
                    "name": "go",
                    "steps": [{"key": "ask", "type": "gate", "detail": "Go?", **leaf}],
                },
                {
                    "name": "otherwise",
                    "steps": [{"key": "tell", "type": "notify", "detail": "Stopped", **leaf}],
                },
            ],
        },
    ]


def test_the_sheet_for_a_linked_task_shows_the_text_dispatch_will_be_held_to(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = linked_task(client, github, tmp_path)
    github.edit_issue(REPO, 1, body="It breaks.<!-- x -->")
    github.comment(REPO, 1, "Me too", author="octocat")
    github.comment(REPO, 1, "hidden one", hidden=True)
    write_workflow(workflows, "ask", TRIAGE, projects="alpha")
    succeeds(claude)

    body = sheet(client, task["id"], "ask").json()

    assert body["approved"] == {
        "title": "issue 1",
        "body": "It breaks.<!-- x -->",
        "comments": [{"author": "octocat", "text": "Me too"}],
        "notes": [],
    }
    dispatch = client.post(
        f"/api/tasks/{task['id']}/runs",
        json={"workflow_id": "ask", "approved": body["approved"], "model": "haiku"},
    )
    assert dispatch.status_code == 201, dispatch.text
    assert dispatch.json()["model"] == "haiku"
    finished(client, dispatch.json()["id"])
    assert models_given(claude) == ["haiku"]


def test_the_sheet_refuses_an_unknown_workflow(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])

    assert sheet(client, task["id"], "nope").status_code == 404


def test_run_summaries_give_each_tasks_latest_run_and_the_step_a_running_one_is_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    busy, done, idle = (make_task(client, project["id"]) for _ in range(3))
    succeeds(claude)
    finished(client, dispatched(client, done["id"], "triage")["id"])
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, busy["id"], "triage")

    found = client.get(f"/api/projects/{project['id']}/run-summaries").json()

    by_task = {s["task_id"]: s for s in found}
    assert idle["id"] not in by_task
    assert set(by_task) == {busy["id"], done["id"]}
    assert (by_task[busy["id"]]["state"], by_task[busy["id"]]["step_key"]) == ("running", "triage")
    assert by_task[busy["id"]]["workflow_name"] == "triage"
    assert by_task[done["id"]]["state"] == "completed"
    assert by_task[done["id"]]["finished_at"] is not None
    (attempt_directory(run) / "cancel").write_text("")
    finished(client, run["id"])


def test_the_sheet_names_the_agents_the_workflows_agent_steps_use(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "nested", NESTED, projects="mine")
    mixed = NESTED.replace("    type: agent\n", "    type: agent\n    agent: codex\n", 1)
    write_workflow(workflows, "mixed", mixed, projects="mine")
    task = make_task(client, project["id"])

    assert sheet(client, task["id"], "nested").json()["agents"] == ["claude-code"]
    assert sheet(client, task["id"], "mixed").json()["agents"] == ["codex"]


def test_the_sheet_counts_the_agents_of_both_blocks_of_a_merge_step(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    text = (
        "version: 1\nname: Land\nprojects: [mine]\nsteps:\n"
        "  - {id: build, type: agent, agent: codex, prompt: Build.}\n"
        "  - {id: land, type: merge, resolve: {agent: claude-code}, fix_checks: {agent: codex}}\n"
    )
    write_workflow(workflows, "land", text)
    only_resolve = text.replace("agent: codex, prompt", "prompt").replace(
        "resolve: {agent: claude-code}, fix_checks: {agent: codex}", "resolve: {agent: codex}"
    )
    write_workflow(workflows, "resolving", only_resolve)
    task = make_task(client, project["id"])

    assert sheet(client, task["id"], "land").json()["agents"] == ["codex", "claude-code"]
    assert sheet(client, task["id"], "resolving").json()["agents"] == ["claude-code", "codex"]
