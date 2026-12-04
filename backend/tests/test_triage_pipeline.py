"""The reference `/triage` Workflow, as shipped in `docs/workflows/triage.yaml`: every test loads
that file, not a copy, and drives an Issue through the branch its category takes.
"""

import json
import shutil
import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished, get_run
from test_projects import make_project
from test_sync import REPO, sync
from test_tasks import board, make_task
from test_web_push import register
from workflow_helpers import listed
from worktree_helpers import updated

SHIPPED = Path(__file__).parents[2] / "docs" / "workflows" / "triage.yaml"
LABELS = ("bug", "enhancement", "needs-triage", "needs-info", "ready-for-agent")
QUESTIONS = "Which version, and what did you expect?"


def returns(claude: Path, outcome: str, category: str = "bug") -> None:
    structured = {"outcome": outcome, "category": category, "comment": QUESTIONS}
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(structured)]
    )


def a_project(client: TestClient, tmp_path: Path, parallel: bool) -> dict:
    repository = tmp_path / "repository"
    client.app.state.git.make_repository(repository)
    project = make_project(client, repository, "cdeck", github_repo=REPO)
    return updated(client, project["id"], parallel_sessions=True) if parallel else project


def a_triaged_issue(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> tuple[dict, dict]:
    """Project `cdeck` with Parallel Sessions on, which the file needs for /implement, with the
    shipped file installed, and a Task of Issue 1 labelled `needs-triage`."""
    shutil.copy(SHIPPED, workflows / "triage.yaml")
    github.define_labels(REPO, *LABELS)
    github.open_issue(REPO, 1, "It crashes", "Help.", labels=("needs-triage",))
    project = a_project(client, tmp_path, parallel=True)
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


@pytest.mark.parametrize("outcome", ["ready_for_human", "wontfix", "blocked"])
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


def reply(client: TestClient, run: dict, choice: str, text: str | None = None) -> dict:
    """What the user does about the questions of a Run that is Asking, and the Run once it has
    ended, is At a Gate or is Asking again.
    """
    body = {"attempt_id": run["asking"]["attempt_id"], "choice": choice, "text": text}
    response = client.post(f"/api/runs/{run['id']}/asking", json=body)
    assert response.status_code == 200, response.text
    return finished(client, run["id"])


def test_needs_info_asks_you_having_written_nothing_to_github(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, "needs_info")

    run = run_it(client, task)

    assert run["state"] == "asking"
    assert run["asking"]["step_key"] == "triage"
    assert run["asking"]["questions"] == QUESTIONS
    assert github.writes == []


def prompt_of(call: dict) -> str:
    return call["stdin"] + " ".join(call["argv"])


def test_go_with_recommended_runs_triage_again_and_the_run_carries_on_from_its_new_output(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, "needs_info")
    asked = run_it(client, task)
    brief_ready(claude)

    run = reply(client, asked, "recommended")

    assert run["state"] == "at_gate"
    assert github.writes == []
    first, second = stand_in_claude.calls(claude)
    assert "recommended answer with every question" in " ".join(prompt_of(first).split())
    assert QUESTIONS in prompt_of(second)
    assert "Go with recommended" in prompt_of(second)


@pytest.mark.parametrize("category", ["bug", "enhancement"])
def test_carrying_on_after_triage_comments_the_questions_relabels_notifies_and_completes(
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
    asked = run_it(client, task)

    run = reply(client, asked, "carry_on")

    assert run["state"] == "completed"
    assert took(run)[f"label-{category}-info"] == "succeeded"
    assert took(run)["ask"] == "succeeded"
    assert took(run)["tell-questions"] == "succeeded"
    assert set(github.labels_of(REPO, 1)) == {category, "needs-info"}
    [body] = [w[3] for w in github.writes if w[0] == "post_comment"]
    assert body.startswith(QUESTIONS)
    assert sent(push_sender)[-1] == "It crashes: triage has questions"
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
    first = reply(client, run_it(client, task), "carry_on")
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


BRIEF = "## Agent brief\nFix the crash on startup."


def brief_ready(claude: Path, category: str = "bug") -> None:
    structured = {"outcome": "ready_for_agent", "category": category, "comment": BRIEF}
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(structured)]
    )


def at_the_gate(client: TestClient, task: dict) -> dict:
    run = dispatched(client, task["id"], "triage", approved_text("It crashes", "Help."))
    deadline = time.monotonic() + 20
    while get_run(client, run["id"])["state"] != "at_gate":
        client.app.state.runs.look()
        assert time.monotonic() < deadline, get_run(client, run["id"])
        time.sleep(0.05)
    return get_run(client, run["id"])


def answer(client: TestClient, run_id: int, text: str) -> None:
    response = client.post(f"/api/runs/{run_id}/answer", json={"answer": text})
    assert response.status_code == 200, response.text


def test_ready_for_agent_waits_at_a_gate_having_written_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    brief_ready(claude)

    run = at_the_gate(client, task)

    assert run["gate"]["step_key"] == "approve"
    assert run["gate"]["answers"] == ["go", "no"]
    assert github.writes == []
    assert len(stand_in_claude.calls(claude)) == 1


@pytest.mark.parametrize("category", ["bug", "enhancement"])
def test_go_writes_the_labels_and_brief_then_implements_with_the_brief_in_the_worktree(
    category: str,
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    brief_ready(claude, category)
    gated = at_the_gate(client, task)
    implemented = {"outcome": "done", "summary": "Fixed it."}
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(skills=["mattpocock-skills:implement"]),
            stand_in_claude.result(implemented),
        ],
    )

    answer(client, gated["id"], "go")
    run = finished(client, gated["id"])

    assert run["state"] == "completed"
    assert took(run)[f"label-{category}-ready"] == "succeeded"
    assert took(run)["post-brief"] == "succeeded"
    assert took(run)["implement"] == "succeeded"
    assert set(github.labels_of(REPO, 1)) == {category, "ready-for-agent"}
    [body] = [w[3] for w in github.writes if w[0] == "post_comment"]
    assert body.startswith(BRIEF)
    triage_call, implement_call = stand_in_claude.calls(claude)
    prompt = implement_call["stdin"] + " ".join(implement_call["argv"])
    assert "{{" not in prompt
    assert BRIEF in prompt
    assert "Implement the Issue below" in prompt
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert stored["worktree_path"] is not None
    assert Path(implement_call["cwd"]).resolve() == Path(stored["worktree_path"]).resolve()
    assert sent(push_sender)[-1] == "It crashes: implement done. Fixed it."


def test_no_writes_nothing_to_github_runs_no_implement_and_completes(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    brief_ready(claude)
    gated = at_the_gate(client, task)

    answer(client, gated["id"], "no")
    run = finished(client, gated["id"])

    assert run["state"] == "completed"
    assert took(run)["post-brief"] == "skipped"
    assert took(run)["implement"] == "skipped"
    assert github.writes == []
    assert len(stand_in_claude.calls(claude)) == 1
    assert set(github.labels_of(REPO, 1)) == {"needs-triage"}


def test_the_file_is_unusable_where_parallel_sessions_are_off(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    shutil.copy(SHIPPED, workflows / "triage.yaml")
    github.open_issue(REPO, 1, "It crashes", "Help.", labels=("needs-triage",))
    project = a_project(client, tmp_path, parallel=False)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert "Parallel Sessions" in entry["unusable_reason"]
    response = client.post(f"/api/tasks/{task['id']}/runs", json={"workflow_id": "triage"})
    assert response.status_code == 409


OPEN_QUESTIONS = "Keep the old flag? I recommend dropping it."


def implement_returns(claude: Path, outcome: str, summary: str) -> None:
    structured = {"outcome": outcome, "summary": summary}
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(skills=["mattpocock-skills:implement"]),
            stand_in_claude.result(structured),
        ],
    )


def implement_asking(client: TestClient, task: dict, claude: Path) -> dict:
    """The Run, answered "go" at the Gate, once the implement step has asked."""
    brief_ready(claude)
    gated = at_the_gate(client, task)
    implement_returns(claude, "needs_info", OPEN_QUESTIONS)
    answer(client, gated["id"], "go")
    return finished(client, gated["id"])


def test_implement_asks_you_its_open_questions_wanting_a_recommendation_with_each(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)

    run = implement_asking(client, task, claude)

    assert run["state"] == "asking"
    assert run["asking"]["step_key"] == "implement"
    assert run["asking"]["questions"] == OPEN_QUESTIONS
    assert "report" not in took(run)
    [_, call] = stand_in_claude.calls(claude)
    assert "recommended answer with every question" in " ".join(prompt_of(call).split())


def test_carrying_on_after_implement_only_notifies(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    asked = implement_asking(client, task, claude)
    written = list(github.writes)

    run = reply(client, asked, "carry_on")

    assert run["state"] == "completed"
    assert took(run)["report"] == "succeeded"
    assert github.writes == written
    assert len(stand_in_claude.calls(claude)) == 2
    assert sent(push_sender)[-1] == f"It crashes: implement needs_info. {OPEN_QUESTIONS}"
