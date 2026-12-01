"""The reference `/triage` Workflow, as shipped in `docs/workflows/triage.yaml`: every test loads
that file, not a copy, and drives an Issue through the branch its category takes.
"""

import json
import shutil
from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished
from test_projects import make_project
from test_sync import REPO, sync
from test_tasks import board, make_task
from test_web_push import register
from workflow_helpers import listed

SHIPPED = Path(__file__).parents[2] / "docs" / "workflows" / "triage.yaml"
LABELS = ("bug", "enhancement", "needs-triage", "needs-info")
QUESTIONS = "Which version, and what did you expect?"


def returns(claude: Path, outcome: str, category: str = "bug") -> None:
    structured = {"outcome": outcome, "category": category, "comment": QUESTIONS}
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(structured)]
    )


def a_triaged_issue(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> tuple[dict, dict]:
    """Project `cdeck` with the shipped file installed, and a Task of Issue 1 labelled
    `needs-triage`."""
    shutil.copy(SHIPPED, workflows / "triage.yaml")
    github.define_labels(REPO, *LABELS)
    github.open_issue(REPO, 1, "It crashes", "Help.", labels=("needs-triage",))
    project = make_project(client, tmp_path, "cdeck", github_repo=REPO)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]
    return project, task


def run_it(client: TestClient, task: dict) -> dict:
    run = dispatched(client, task["id"], "triage", approved_text("It crashes", "Help."))
    return finished(client, run["id"])


def sent(push_sender: FakePushSender) -> list[str]:
    return [json.loads(payload)["text"] for _, payload in push_sender.sent]


def took(run: dict) -> dict[str, str]:
    return {s["key"]: s["state"] for s in run["steps"]}


def test_the_shipped_file_is_valid_and_listed_for_a_task_of_its_project(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)

    [entry] = listed(client, task["id"])

    assert entry["id"] == "triage"
    assert entry["name"] == "triage"
    assert entry["usable"] is True, entry["unusable_reason"]


def test_the_shipped_file_is_not_listed_for_a_task_of_another_project(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    shutil.copy(SHIPPED, workflows / "triage.yaml")
    other = make_project(client, tmp_path, "other")
    task = make_task(client, other["id"])

    assert listed(client, task["id"]) == []


@pytest.mark.parametrize("outcome", ["ready_for_human", "wontfix", "blocked", "ready_for_agent"])
def test_every_other_outcome_only_notifies_and_writes_nothing(
    outcome: str,
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, outcome)

    run = run_it(client, task)

    assert run["state"] == "completed"
    assert took(run)["triage"] == "succeeded"
    assert took(run)["ask"] == "skipped"
    assert github.writes == []
    [text] = sent(push_sender)
    assert text.startswith("It crashes: triage says")


@pytest.mark.parametrize("category", ["bug", "enhancement"])
def test_needs_input_comments_the_questions_relabels_notifies_and_completes_the_run(
    category: str,
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    project, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, "needs_info", category)

    run = run_it(client, task)

    assert run["state"] == "completed"
    assert took(run)[f"label-{category}-info"] == "succeeded"
    assert took(run)["ask"] == "succeeded"
    assert took(run)["tell-questions"] == "succeeded"
    assert set(github.labels_of(REPO, 1)) == {category, "needs-info"}
    [body] = [w[3] for w in github.writes if w[0] == "post_comment"]
    assert body.startswith(QUESTIONS)
    assert sent(push_sender) == ["It crashes: triage has questions"]
    # The board learns of it through the Sync that follows, and the Task is free again.
    [card] = board(client, project["id"])["later"]
    assert set(card["issue_labels"]) == {category, "needs-info"}
    assert client.get(f"/api/tasks/{task['id']}/runs").json()[0]["state"] == "completed"


def test_the_agent_step_only_proposes_it_is_read_only_and_writes_nothing_itself(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, "wontfix")

    run_it(client, task)

    [call] = stand_in_claude.calls(claude)
    assert "{{" not in call["stdin"] + " ".join(call["argv"])
    assert "Change nothing on GitHub" in call["stdin"] + " ".join(call["argv"])
    assert github.writes == []


def test_a_reply_to_the_questions_gets_a_new_run(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, "needs_info")
    first = run_it(client, task)
    assert first["state"] == "completed"
    github.comment(REPO, 1, "Version 2.1, and I expected no crash.", author="reporter")
    returns(claude, "wontfix")

    visible = github.comments(REPO, 1).visible
    approved = approved_text(
        "It crashes", "Help.", [{"author": c.author, "text": c.body} for c in visible]
    )
    second = dispatched(client, task["id"], "triage", approved)
    second = finished(client, second["id"])

    assert second["id"] != first["id"]
    assert second["state"] == "completed"
    assert took(second)["tell-wontfix"] == "succeeded"
    runs = client.get(f"/api/tasks/{task['id']}/runs").json()
    assert [r["state"] for r in runs] == ["completed", "completed"]
