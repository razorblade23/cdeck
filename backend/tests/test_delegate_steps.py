"""A Delegate step: one Answer at a Gate begins a Child Run on each Sub-issue a creating Issue step
made (ADR-0024).
"""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished, get_run, models_given
from test_creating_issue_steps import ITEMS, answer, tasks_by_number
from test_projects import make_project
from test_run_cancelling import wait_for_supervisor_to_end
from test_sync import REPO, sync
from test_tasks import board
from test_triggers import runs_of
from workflow_helpers import write_workflow
from worktree_helpers import updated

PARENT = """\
version: 1
projects: [mine]
steps:
  - id: plan
    type: agent
    changes_files: false
    prompt: Plan it.
    output:
      type: object
      required: [subtasks]
      properties:
        subtasks: {type: array}
  - id: ok
    type: gate
    message: Create them
    answers: [go, no]
  - id: make
    type: issue
    create: {from: plan.subtasks}
  - id: hand
    type: delegate
    tasks: make
    workflow: child
    approved_by: ok
"""
WRAP_UP = """\
  - id: wrap
    type: gate
    message: Wrap it up
    answers: [done]
"""
CHILD = """\
version: 1
projects: [mine]
name: Child flow
steps:
  - id: build
    type: agent
    prompt: |
      Build "{{ task.title }}".

      {{ issue }}
    output:
      type: object
      required: [summary]
      properties:
        summary: {type: string}
"""
SUMMARY = {"summary": "built"}


@pytest.fixture(autouse=True)
def children_commit(git: FakeGit, tmp_path: Path) -> None:
    """The Project's working directory is a repository, and each Child Run's Agent commits."""
    git.make_repository(tmp_path)
    git.commits_on_add = True


def plan_then(claude: Path, *children: dict, plan: list | None = None) -> None:
    """The stand-in Agent: its first call plans, and the calls after it are the children's."""
    planned = stand_in_claude.result({"subtasks": ITEMS if plan is None else plan})
    built = {"lines": [stand_in_claude.init(), stand_in_claude.result(SUMMARY)]}
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(), planned]},
            *(children or (built,)),
        ],
    )


def delegating(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    *children: dict,
    after: str = "",
    plan: list | None = None,
    model: str | None = None,
) -> tuple[dict, dict]:
    """A Linked Task on issue 1 and a Run of the Workflow that delegates, At its first Gate with
    the list planned. Returns the Project and the Run.
    """
    github.open_issue(REPO, 1, "the big one")
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    project = updated(client, project["id"], parallel_sessions=True)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]
    write_workflow(workflows, "child", CHILD)
    write_workflow(workflows, "flow", PARENT + after)
    plan_then(claude, *children, plan=plan)
    run = dispatched(client, task["id"], "flow", approved_text("the big one"), model)
    at_gate = finished(client, run["id"], timeout=60)
    assert at_gate["state"] == "at_gate", at_gate
    return project, at_gate


def children_of(client: TestClient, run: dict) -> list[dict]:
    return [get_run(client, c["run_id"]) for c in get_run(client, run["id"])["children"]]


def child_states(client: TestClient, run: dict) -> list[str]:
    return [c["state"] for c in children_of(client, run)]


def hang() -> dict:
    return {"lines": [stand_in_claude.init()], "hang": True}


def test_the_gate_shows_the_child_workflow_and_the_list_as_it_will_be_written(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, github, tmp_path, workflows, claude)

    [shown] = run["gate"]["delegations"]

    assert shown["workflow_id"] == "child"
    assert shown["workflow_name"] == "Child flow"
    assert shown["problem"] is None
    assert shown["items"] == [{"title": i["title"], "body": i["body"]} for i in ITEMS]
    assert github.writes == []


def test_the_shown_list_leaves_out_what_the_text_could_forge_or_notify(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    items = [{"title": "Ping @bob", "body": "cc @org/team <!-- hidden -->done"}]
    _, run = delegating(client, github, tmp_path, workflows, claude, plan=items)

    [shown] = run["gate"]["delegations"]

    [item] = shown["items"]
    assert "@bob" not in item["title"]
    assert "@org/team" not in item["body"]
    assert "hidden" not in item["body"]


def test_a_gate_no_delegate_step_names_shows_nothing_of_the_kind(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, github, tmp_path, workflows, claude, after=WRAP_UP)
    assert answer(client, run["id"], "go").status_code == 200
    at_wrap = finished(client, run["id"])

    assert at_wrap["gate"]["step_key"] == "wrap"
    assert at_wrap["gate"]["delegations"] == []


def test_one_go_begins_a_child_run_on_each_sub_issue_and_the_parent_goes_on_once_queued(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude)

    assert answer(client, run["id"], "go").status_code == 200
    parent = finished(client, run["id"])

    # Without a Join, the Parent Run ends as soon as its children are Queued.
    assert parent["state"] == "completed"
    [hand] = [s for s in parent["steps"] if s["key"] == "hand"]
    assert hand["state"] == "succeeded"
    tasks = tasks_by_number(client, project)
    numbers = github.sub_issues_of(REPO, 1)
    children = children_of(client, parent)
    assert [c["task_id"] for c in children] == [tasks[n]["id"] for n in numbers]
    assert [c["workflow_id"] for c in children] == ["child"] * 3
    assert hand["output"] == {
        "runs": [
            {"index": i, "task_id": c["task_id"], "run_id": c["id"]} for i, c in enumerate(children)
        ]
    }
    for child in children:
        assert child["parent"] == {
            "run_id": parent["id"],
            "task_id": parent["task_id"],
            "task_title": "the big one",
            "workflow_name": "flow",
            "state": "completed",
            "base": None,
            "created_at": parent["created_at"],
            "finished_at": parent["finished_at"],
        }
        assert child["approval"]["gate"] == "ok"
        assert child["approval"]["answer"] == "go"
        assert child["approval"]["at"] is not None
    # Each Child Run is on the Task's own Run list too, and the Parent Run has no parent.
    assert parent["parent"] is None and parent["approval"] is None
    assert [r["id"] for r in runs_of(client, project)] == [
        parent["id"],
        *[c["id"] for c in children],
    ]


def test_children_are_queued_in_list_order_behind_the_cap_of_one_agent_step(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, github, tmp_path, workflows, claude, hang())
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    children = children_of(client, parent)

    assert [c["state"] for c in children] == ["running", "queued", "queued"]
    assert [c["queued_for"] for c in children] == [None, "cap", "cap"]
    assert [c["id"] for c in children] == sorted(c["id"] for c in children)
    for child in children:
        client.post(f"/api/runs/{child['id']}/cancel")
    wait_for_supervisor_to_end(client)


def test_each_child_runs_in_turn_on_the_text_cdeck_wrote(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, github, tmp_path, workflows, claude)
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    done = [finished(client, c["id"], timeout=60) for c in children_of(client, parent)]

    assert [c["state"] for c in done] == ["completed"] * 3
    prompts = [call["stdin"] for call in stand_in_claude.calls(claude)[1:]]
    assert len(prompts) == 3
    for prompt, item in zip(prompts, ITEMS, strict=True):
        assert f'Build "{item["title"]}"' in prompt
        assert item["body"] in prompt


def test_each_child_run_runs_with_the_model_its_parent_was_dispatched_with(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, github, tmp_path, workflows, claude, model="sonnet")
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    done = [finished(client, c["id"], timeout=60) for c in children_of(client, parent)]

    assert [c["state"] for c in done] == ["completed"] * 3
    assert [c["model"] for c in done] == ["sonnet"] * 3
    assert models_given(claude) == ["sonnet"] * 4  # the plan, then each child's build


def test_an_issue_edited_before_its_child_begins_still_begins_it_and_leaves_a_note(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude)
    answer(client, run["id"], "go")
    client.app.state.runs.look()  # creates the Sub-issues; the Delegate step is next
    first, second, _ = github.sub_issues_of(REPO, 1)
    github.edit_issue(REPO, first, title="Renamed on GitHub", body="Something else.")

    parent = finished(client, run["id"])

    children = children_of(client, parent)
    assert len(children) == 3
    tasks = tasks_by_number(client, project)
    # The note is on the Child Run, which the Card's summary carries too, not a Trigger note.
    assert "cdeck wrote" in children[0]["issue_edit_note"]
    assert [c["issue_edit_note"] for c in children[1:]] == [None, None]
    listed = client.get(f"/api/projects/{project['id']}/run-summaries").json()
    summaries = {s["task_id"]: s for s in listed}
    assert "cdeck wrote" in summaries[children[0]["task_id"]]["issue_edit_note"]
    assert summaries[children[1]["task_id"]]["issue_edit_note"] is None
    for n in (first, second):
        assert client.get(f"/api/tasks/{tasks[n]['id']}/trigger-notes").json() == []
    finished(client, children[0]["id"], timeout=60)
    prompt = stand_in_claude.calls(claude)[1]["stdin"]
    assert 'Build "First piece"' in prompt and "Something else." not in prompt


def test_a_child_workflow_that_is_unusable_fails_the_step_and_begins_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude)
    (workflows / "child.yaml").unlink()

    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    assert parent["state"] == "failed"
    hand = parent["steps"][-1]
    assert (hand["key"], hand["state"], hand["failure_reason"]) == (
        "hand",
        "failed",
        "child_workflow_unusable",
    )
    assert "child" in hand["failure_message"]
    assert [r["id"] for r in runs_of(client, project)] == [parent["id"]]


def test_a_child_workflow_that_is_invalid_fails_the_step_and_begins_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude)
    write_workflow(workflows, "child", "version: 1\nprojects: [mine]\nsteps: []\n")

    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    assert parent["state"] == "failed"
    assert parent["steps"][-1]["failure_reason"] == "child_workflow_unusable"
    assert "not valid" in parent["steps"][-1]["failure_message"]
    assert [r["id"] for r in runs_of(client, project)] == [parent["id"]]


def test_a_child_workflow_that_does_not_name_the_project_fails_the_step(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    (tmp_path / "elsewhere").mkdir()
    make_project(client, tmp_path / "elsewhere", "other")
    project, run = delegating(client, github, tmp_path, workflows, claude)
    write_workflow(workflows, "child", CHILD.replace("[mine]", "[other]"))

    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    assert parent["state"] == "failed"
    assert parent["steps"][-1]["failure_reason"] == "child_workflow_unusable"
    assert "does not name" in parent["steps"][-1]["failure_message"]
    assert [r["id"] for r in runs_of(client, project)] == [parent["id"]]


def test_a_child_workflow_that_came_to_have_a_delegate_step_fails_the_step_at_run_time(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude)
    # Valid when Dispatched; the file was edited since.
    write_workflow(workflows, "child", PARENT.replace("workflow: child", "workflow: other"))

    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    assert parent["state"] == "failed"
    assert parent["steps"][-1]["failure_reason"] == "child_workflow_unusable"
    assert "Delegate" in parent["steps"][-1]["failure_message"]
    assert [r["id"] for r in runs_of(client, project)] == [parent["id"]]


def test_a_child_workflow_that_came_to_declare_a_track_fails_the_step_at_run_time(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude)
    # Valid when Dispatched; the file was edited since.
    write_workflow(
        workflows,
        "child",
        "version: 1\nprojects: [mine]\nsteps:\n"
        "  - id: build\n    type: agent\n"
        "    track: {when: {size: [small]}, value: size, reason: why}\n"
        "    output:\n      type: object\n      required: [size, why]\n      properties:\n"
        "        size: {type: string, enum: [small, large]}\n"
        "        why: {type: string}\n",
    )

    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    assert parent["state"] == "failed"
    assert parent["steps"][-1]["failure_reason"] == "child_workflow_unusable"
    assert "Track" in parent["steps"][-1]["failure_message"]
    assert [r["id"] for r in runs_of(client, project)] == [parent["id"]]


def test_a_child_task_that_already_has_an_unfinished_run_fails_the_step_and_begins_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude)
    write_workflow(
        workflows,
        "waiting",
        "version: 1\nprojects: [mine]\nsteps:\n  - {id: g, type: gate, "
        "message: Wait, answers: [go]}\n",
    )
    answer(client, run["id"], "go")
    client.app.state.runs.look()  # creates the Sub-issues
    sync(client, project["id"])
    number = github.sub_issues_of(REPO, 1)[1]
    task = tasks_by_number(client, project)[number]
    held = dispatched(
        client,
        task["id"],
        "waiting",
        approved_text(github.title_of(REPO, number), github.body_of(REPO, number)),
    )

    parent = finished(client, run["id"])

    assert parent["state"] == "failed"
    assert parent["steps"][-1]["failure_reason"] == "child_task_unavailable"
    assert [r["id"] for r in runs_of(client, project)] == [parent["id"], held["id"]]


def test_cancelling_the_parent_run_cancels_its_unfinished_child_runs(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, github, tmp_path, workflows, claude, hang(), after=WRAP_UP)
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])
    assert parent["state"] == "at_gate"
    assert child_states(client, parent) == ["running", "queued", "queued"]

    assert client.post(f"/api/runs/{parent['id']}/cancel").status_code == 200

    children = children_of(client, parent)
    assert [(c["state"], c["cancelled_by"]) for c in children] == [("cancelled", "user")] * 3
    wait_for_supervisor_to_end(client)


def test_a_child_run_that_has_ended_stays_as_it_is_when_the_parent_is_cancelled(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    built = {"lines": [stand_in_claude.init(), stand_in_claude.result(SUMMARY)]}
    _, run = delegating(client, github, tmp_path, workflows, claude, built, hang(), after=WRAP_UP)
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])
    first = children_of(client, parent)[0]
    assert finished(client, first["id"], timeout=60)["state"] == "completed"

    client.post(f"/api/runs/{parent['id']}/cancel")

    assert child_states(client, parent)[0] == "completed"
    assert child_states(client, parent)[1:] == ["cancelled", "cancelled"]
    wait_for_supervisor_to_end(client)


def test_cancelling_a_child_run_leaves_the_parent_run_going(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, github, tmp_path, workflows, claude, hang(), after=WRAP_UP)
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])
    first, second, _ = children_of(client, parent)

    assert client.post(f"/api/runs/{second['id']}/cancel").status_code == 200

    assert get_run(client, parent["id"])["state"] == "at_gate"
    assert child_states(client, parent) == ["running", "cancelled", "queued"]
    client.post(f"/api/runs/{first['id']}/cancel")
    wait_for_supervisor_to_end(client)


def test_deleting_the_parent_task_cancels_the_children_and_leaves_them_without_a_parent(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude, hang(), after=WRAP_UP)
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])
    ids = [c["id"] for c in children_of(client, parent)]

    assert client.delete(f"/api/tasks/{parent['task_id']}").status_code == 204

    children = [get_run(client, i) for i in ids]
    assert [c["state"] for c in children] == ["cancelled"] * 3
    assert [c["parent"] for c in children] == [None] * 3
    wait_for_supervisor_to_end(client)


def test_the_cards_summaries_link_a_child_run_to_its_parent_and_count_a_parents_children(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, github, tmp_path, workflows, claude, hang(), after=WRAP_UP)
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])

    found = client.get(f"/api/projects/{project['id']}/run-summaries").json()

    by_run = {s["run_id"]: s for s in found}
    assert (by_run[parent["id"]]["parent_run_id"], by_run[parent["id"]]["child_run_count"]) == (
        None,
        3,
    )
    for child in children_of(client, parent):
        assert (by_run[child["id"]]["parent_run_id"], by_run[child["id"]]["child_run_count"]) == (
            parent["id"],
            0,
        )
    client.post(f"/api/runs/{parent['id']}/cancel")
    wait_for_supervisor_to_end(client)


def test_a_child_run_that_needs_you_is_listed_on_its_own_with_its_parent(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    broken = {"lines": [stand_in_claude.init(), stand_in_claude.result({"wrong": 1})]}
    built = {"lines": [stand_in_claude.init(), stand_in_claude.result({"summary": "built"})]}
    _, run = delegating(
        client, github, tmp_path, workflows, claude, broken, built, built, after=WRAP_UP
    )
    answer(client, run["id"], "go")
    parent = finished(client, run["id"])
    children = [finished(client, c["id"], timeout=60) for c in children_of(client, parent)]

    found = {
        i["run_id"]: i for i in client.get("/api/desk").json()["needs_you"] if i["kind"] == "run"
    }

    assert children[0]["state"] == "failed"
    assert set(found) == {parent["id"], children[0]["id"]}  # the completed ones are not news
    assert found[children[0]["id"]]["parent_run_id"] == parent["id"]
    assert found[children[0]["id"]]["parent_task_title"] == parent["task_title"]
    assert found[parent["id"]]["parent_run_id"] is None
