"""The reference Triage Workflow, as shipped in `docs/workflows/triage.yaml`: every test loads
that file, not a copy. It only triages: it asks, notifies or assesses the Issue, which ends the Run
and begins the Workflow of the Track the Project's rules give the Assessment.
"""

import shutil
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender, texts
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished
from test_projects import make_project
from test_sync import REPO, sync
from test_tasks import board, make_task
from test_track_handover import described
from test_web_push import register
from track_helpers import pick
from workflow_helpers import listed
from worktree_helpers import updated

SHIPPED = Path(__file__).parents[2] / "docs" / "workflows" / "triage.yaml"
LABELS = ("bug", "enhancement", "needs-triage", "needs-info", "ready-for-agent")
QUESTIONS = "Which version, and what did you expect?"


def returns(claude: Path, outcome: str, category: str = "bug") -> None:
    structured = {
        "outcome": outcome,
        "category": category,
        "comment": QUESTIONS,
        **described("small"),
        "reason": "Because.",
    }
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
    """Project `cdeck` with the shipped file installed, and a Task of Issue 1 labelled
    `needs-triage`."""
    shutil.copy(SHIPPED, workflows / "triage.yaml")
    github.open_issue(REPO, 1, "It crashes", "Help.", labels=("needs-triage",))
    project = a_project(client, tmp_path, parallel=True)
    sync(client, project["id"])
    [task] = board(client, project["id"])["later"]
    return project, task


def run_it(client: TestClient, task: dict) -> dict:
    run = dispatched(client, task["id"], "triage", approved_text("It crashes", "Help."))
    return finished(client, run["id"])


def took(run: dict) -> dict[str, str]:
    return {s["key"]: s["state"] for s in run["steps"]}


def test_the_shipped_file_is_valid_and_declares_assess_and_no_track(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)

    [entry] = listed(client, task["id"])

    assert entry["usable"] is True, entry["unusable_reason"]
    text = SHIPPED.read_text()
    assert "assess:" in text and "track:" not in text
    assert "{{ kinds }}" in text and "{{ areas }}" in text and "{{ tracks }}" not in text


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


@pytest.mark.parametrize("outcome", ["wontfix", "blocked"])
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
    [text] = texts(push_sender)
    assert text.startswith("Triage says")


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
    returns(claude, "wontfix")

    run = reply(client, asked, "recommended")

    assert run["state"] == "completed"
    assert took(run)["tell-wontfix"] == "succeeded"
    assert github.writes == []
    first, second = stand_in_claude.calls(claude)
    assert "recommended answer with every question" in " ".join(prompt_of(first).split())
    assert QUESTIONS in prompt_of(second)
    assert "Go with recommended" in prompt_of(second)


@pytest.mark.parametrize("category", ["bug", "enhancement"])
def test_carrying_on_after_triage_notes_the_questions_relabels_notifies_and_completes(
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
    # The labels are cdeck's, on the Task; the Issue on GitHub keeps what it had.
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert {(x["name"], x["origin"]) for x in stored["labels"]} == {
        (category, "cdeck"),
        ("needs-info", "cdeck"),
    }
    assert github.labels_of(REPO, 1) == ("needs-triage",)
    [note] = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert (note["author"], note["text"]) == ("cdeck", QUESTIONS)
    assert github.writes == []
    assert texts(push_sender)[-1] == "Triage has questions. It needs your Answer."
    # The Task is free again.
    [card] = board(client, project["id"])["later"]
    assert {x["name"] for x in card["labels"]} == {category, "needs-info"}
    assert client.get(f"/api/tasks/{task['id']}/runs").json()[0]["state"] == "completed"


def test_the_agent_step_only_proposes_it_is_read_only_and_writes_nothing_itself(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, "wontfix")

    run_it(client, task)

    [call] = stand_in_claude.calls(claude)
    assert "{{" not in call["stdin"] + " ".join(call["argv"])
    assert "Change nothing, in cdeck or on GitHub" in call["stdin"] + " ".join(call["argv"])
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
        "It crashes",
        "Help.",
        [{"author": c.author, "text": c.body} for c in visible],
        notes=[{"author": "cdeck", "text": QUESTIONS}],
    )
    second = dispatched(client, task["id"], "triage", approved)
    second = finished(client, second["id"])

    assert second["id"] != first["id"]
    assert second["state"] == "completed"
    assert took(second)["tell-wontfix"] == "succeeded"
    runs = client.get(f"/api/tasks/{task['id']}/runs").json()
    assert [r["state"] for r in runs] == ["completed", "completed"]


WORKFLOWS = SHIPPED.parent
# The Workflow picked for each Track, what its first Agent step returns, and where its Run waits.
FOLLOW_ON = {
    "trivial": (
        "trivial",
        {"outcome": "done", "summary": "Fixed.", "track": "small", "reason": "-"},
        "completed",
    ),
    "small": ("small", {"outcome": "done", "category": "bug", "brief": "Brief."}, "at_gate"),
    "large": (
        "breakdown",
        {
            "outcome": "needs_info",
            "decisions": "-",
            "questions": "Q1 - Which? Recommended: A.",
            "track": "human",
            "reason": "x",
        },
        "asking",
    ),
}


CLEAN_REVIEW = {
    "verdict": "clean",
    "brief": "",
    "judgement": "None.",
    "standards": "-",
    "spec": "-",
    "questions": "",
}


def routed(track: str) -> dict:
    return {
        "outcome": "routed",
        "category": "bug",
        "comment": "Notes.",
        **described(track),
        "reason": "Because.",
    }


@pytest.mark.parametrize("track", ["trivial", "small", "large"])
def test_a_routed_issue_is_assessed_ends_the_run_and_begins_its_tracks_workflow(
    track: str,
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = a_triaged_issue(client, github, tmp_path, workflows)
    for name in ("trivial", "small", "breakdown", "implement"):
        shutil.copy(WORKFLOWS / f"{name}.yaml", workflows / f"{name}.yaml")
    # The test repository has no `backend` or `frontend` for the Verify commands of `trivial`'s
    # `implement` Step to run in, and Verify is covered by test_verify_steps.py.
    trivial = yaml.safe_load((workflows / "trivial.yaml").read_text())
    for step in trivial["steps"]:
        if step["id"] == "implement":
            del step["verify"]
    (workflows / "trivial.yaml").write_text(yaml.safe_dump(trivial, sort_keys=False))
    picked, following, state = FOLLOW_ON[track]
    patched = pick(
        client, project["id"], triage="triage", trivial="trivial", small="small", large="breakdown"
    )
    assert patched.status_code == 200, patched.text
    init = stand_in_claude.init(
        skills=[
            "mattpocock-skills:triage",
            "mattpocock-skills:implement",
            "mattpocock-skills:code-review",
            "breakdown-grill",
        ]
    )
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [init, stand_in_claude.result(routed(track))]},
            {"lines": [init, stand_in_claude.result(following)]},
            # Of the review and the full test suite, which only `trivial` gets to.
            {"lines": [init, stand_in_claude.result(CLEAN_REVIEW)]},
            {"lines": [init, stand_in_claude.result({"outcome": "passed", "summary": "-"})]},
        ],
    )

    ended = run_it(client, task)

    assert ended["state"] == "completed"
    assert took(ended)["route"] == "skipped"
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert (stored["track"], stored["assessment_reason"]) == (track, "Because.")
    assert (stored["kind"], stored["effort"], stored["areas"]) == ("technical", track, [])
    follow = finished(client, ended["follow_on"]["run_id"])
    assert follow["workflow_id"] == picked, follow
    assert follow["state"] == state, follow["steps"]
    assert follow["track"] == track
    assert github.writes == []


def test_a_human_issue_begins_no_run_and_is_ready_for_you(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(routed("human"))],
    )

    ended = run_it(client, task)

    assert ended["state"] == "completed"
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert stored["track"] == "human"
    assert "ready-for-human" in [label["name"] for label in stored["labels"]]
    assert len(client.get(f"/api/tasks/{task['id']}/runs").json()) == 1
    assert github.writes == []
