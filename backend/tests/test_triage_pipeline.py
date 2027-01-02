"""The reference Triage Workflow, as shipped in `docs/workflows/triage.yaml`: every test loads
that file, not a copy. It only triages: it asks, or assesses the Task with a Note, which
ends the Run and begins the Workflow of the Track the Project's rules give the Assessment
(ADR-0089).
"""

import shutil
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender, the_message
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from run_helpers import approved_text, dispatched, finished
from test_follow_on_notes import held_notes
from test_intake import waiting
from test_projects import make_project
from test_sync import REPO
from test_take_on import taken
from test_tasks import board, make_task
from test_track_handover import described
from test_web_push import register
from track_helpers import add_kinds, pick, project_of, set_track
from workflow_helpers import listed, minimal
from worktree_helpers import updated

SHIPPED = Path(__file__).parents[2] / "docs" / "workflows" / "triage.yaml"
NOTE = "Lives in `app.kt:12`. The crash is confirmed."
QUESTIONS = "Which version, and what did you expect?"


def triaged(suggestion: str = "none", track: str = "small", **output: object) -> dict:
    """What the Agent of the shipped file returns."""
    return {
        **described(track),
        "claim": "confirmed",
        "likelihood": "not_a_bug",
        "harm": "not_a_bug",
        "risk_reason": "-",
        "suggestion": suggestion,
        "suggestion_reason": QUESTIONS if suggestion == "needs_info" else "-",
        "related": [],
        "overlaps": [],
        "note": NOTE,
        "reason": "Because.",
        **output,
    }


def returns(claude: Path, suggestion: str = "none", **output: object) -> None:
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(triaged(suggestion, **output))],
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
    sync_and_take_on(client, project["id"])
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


def test_the_shipped_step_is_read_only_with_no_skill_or_grant_and_a_model_of_its_own() -> None:
    document = yaml.safe_load(SHIPPED.read_text())
    step = document["steps"][0]

    assert not {"skill", "grants"} & set(step) and "grants" not in document
    assert (step["changes_files"], step["model"], step["thinking"]) == (False, "sonnet", "medium")
    assert step["limits"] == {"minutes": 10, "usd": 2}
    assert "(Your Project's own rules go here.)" in step["prompt"].splitlines()
    assert set(step["output"]["required"]) == set(step["output"]["properties"])
    assert "enum" not in step["output"]["properties"]["kind"]
    assert "overlaps" not in step["assess"]


@pytest.mark.parametrize(
    ("suggestion", "state"),
    [
        ("none", "completed"),
        # Without a related Task these suggest nothing to wait for.
        ("duplicate", "completed"),
        ("blocked", "completed"),
        ("already_done", "at_gate"),
        ("not_worth_doing", "at_gate"),
    ],
)
def test_every_suggestion_but_needs_info_assesses_the_task_and_writes_the_note(
    suggestion: str,
    state: str,
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, suggestion)

    run = run_it(client, task)

    assert run["state"] == state, run["steps"]
    [note] = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert (note["category"], note["text"]) == ("triage", NOTE)
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert stored["effort"] == (None if state == "at_gate" else "small")
    assert github.writes == []


# A Project unlike cdeck: a cookbook in a plain folder, whose Kinds, Areas and Tracks are its own,
# with no Kind for bugs and no code.
COOKBOOK_KINDS = {"recipe": "A new dish.", "proofread": "Read a chapter for mistakes."}
COOKBOOK_AREAS = [
    {"name": "baking", "description": "Bread and cakes."},
    {"name": "index", "description": "The index at the back."},
]


def a_cookbook(client: TestClient, tmp_path: Path, workflows: Path) -> tuple[dict, dict]:
    folder = tmp_path / "cookbook"
    folder.mkdir()
    project = make_project(client, folder, "cookbook")
    text = SHIPPED.read_text().replace("\nprojects: [cdeck]\n", "\nprojects: [cookbook]\n")
    (workflows / "triage.yaml").write_text(text)
    add_kinds(client, project["id"], **COOKBOOK_KINDS)
    response = client.patch(f"/api/projects/{project['id']}", json={"areas": COOKBOOK_AREAS})
    assert response.status_code == 200, response.text
    minimal(workflows, "check-the-oven", "cookbook")
    assert pick(client, project["id"], triage="triage", recipe="check-the-oven").is_success
    rules = project_of(client, project["id"])["tracks"]
    for each in rules:
        each["start_when_taken_on"] = each["name"] == "recipe"
    response = client.patch(f"/api/projects/{project['id']}", json={"tracks": rules})
    assert response.status_code == 200, response.text
    other = make_task(client, project["id"], "Write a rye loaf")
    set_track(client, other["id"], "recipe")
    return project, waiting(client, project, "Add a sourdough", body="With a starter.")


def test_a_project_with_kinds_of_its_own_and_none_for_bugs_goes_from_take_on_to_its_track(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_cookbook(client, tmp_path, workflows)
    returns(claude, kind="recipe", effort="small", areas=["baking"])

    run = finished(client, taken(client, task["id"])["run"]["id"])

    assert (run["workflow_id"], run["state"]) == ("triage", "completed"), run["steps"]
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert (stored["kind"], stored["areas"], stored["track"]) == ("recipe", ["baking"], "recipe")
    follow = finished(client, run["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["state"]) == ("check-the-oven", "at_gate")
    [note] = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert (note["author"], note["category"], note["text"]) == ("cdeck", "triage", NOTE)
    assert ("cdeck", NOTE) in held_notes(client, follow["id"])
    [call] = stand_in_claude.calls(claude)
    asked = prompt_of(call)
    assert "{{" not in asked
    assert "recipe: A new dish." in asked and "index: The index at the back." in asked
    assert "Add a sourdough" in asked


def test_needs_info_carried_on_notes_the_questions_labels_needs_info_and_assesses_nothing(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    project, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, "needs_info")
    asked = run_it(client, task)

    run = reply(client, asked, "carry_on")

    assert run["state"] == "completed"
    assert took(run)["ask"] == "succeeded"
    assert took(run)["tell-questions"] == "succeeded"
    # The label is cdeck's, on the Task; the Issue on GitHub keeps what it had.
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert {(x["name"], x["origin"]) for x in stored["labels"]} == {("needs-info", "cdeck")}
    assert (stored["kind"], stored["effort"]) == (None, None)
    assert github.labels_of(REPO, 1) == ("needs-triage",)
    [note] = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert (note["author"], note["category"], note["text"]) == ("cdeck", None, QUESTIONS)
    assert github.writes == []
    assert the_message(push_sender) == "Triage has questions. It needs your Answer."
    # The Task is free again.
    [card] = board(client, project["id"])["later"]
    assert {x["name"] for x in card["labels"]} == {"needs-info"}
    assert client.get(f"/api/tasks/{task['id']}/runs").json()[0]["state"] == "completed"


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
    returns(claude)

    run = reply(client, asked, "recommended")

    assert run["state"] == "completed"
    assert took(run)["route"] == "skipped"
    assert github.writes == []
    first, second = stand_in_claude.calls(claude)
    assert "each with a recommended answer" in " ".join(prompt_of(first).split())
    assert QUESTIONS in prompt_of(second)
    assert "Go with recommended" in prompt_of(second)


def test_the_agent_step_only_proposes_it_is_read_only_and_writes_nothing_itself(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude)

    run_it(client, task)

    [call] = stand_in_claude.calls(claude)
    assert "{{" not in prompt_of(call)
    assert "you change nothing" in prompt_of(call)
    assert github.writes == []


def test_a_reply_to_the_questions_gets_a_new_run(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    returns(claude, "needs_info")
    first = reply(client, run_it(client, task), "carry_on")
    assert first["state"] == "completed"
    github.comment(REPO, 1, "Version 2.1, and I expected no crash.", author="reporter")
    returns(claude)

    [asked] = client.get(f"/api/tasks/{task['id']}/notes").json()

    visible = github.comments(REPO, 1).visible
    approved = approved_text(
        "It crashes",
        "Help.",
        [{"author": c.author, "text": c.body} for c in visible],
        notes=[{"author": "cdeck", "text": QUESTIONS, "id": asked["id"]}],
    )
    second = dispatched(client, task["id"], "triage", approved)
    second = finished(client, second["id"])

    assert second["id"] != first["id"]
    assert second["state"] == "completed"
    assert took(second)["route"] == "skipped"
    runs = client.get(f"/api/tasks/{task['id']}/runs").json()
    assert [r["state"] for r in runs] == ["completed", "completed"]


WORKFLOWS = SHIPPED.parent
# The Workflow picked for each Track, what its first Agent step returns, and where its Run waits.
FOLLOW_ON = {
    "trivial": (
        "trivial",
        {"outcome": "done", "summary": "Fixed.", "checked": "-", "pages": "", "reason": "-"},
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
    "findings": [],
    "tidy_ups": "none",
    "brief": "",
    "page_check": "not_needed",
    "head": "0" * 40,
    "note": "",
    "questions": "",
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
    picked, following, state = FOLLOW_ON[track]
    patched = pick(
        client, project["id"], triage="triage", trivial="trivial", small="small", large="breakdown"
    )
    assert patched.status_code == 200, patched.text
    init = stand_in_claude.init(
        skills=[
            "mattpocock-skills:triage",  # of `small`'s brief
            "mattpocock-skills:implement",
            "mattpocock-skills:code-review",
            "breakdown-grill",
        ]
    )
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [init, stand_in_claude.result(triaged(track=track))]},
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
        lines=[stand_in_claude.init(), stand_in_claude.result(triaged(track="human"))],
    )

    ended = run_it(client, task)

    assert ended["state"] == "completed"
    stored = client.get(f"/api/tasks/{task['id']}").json()
    assert stored["track"] == "human"
    assert "ready-for-human" in [label["name"] for label in stored["labels"]]
    assert len(client.get(f"/api/tasks/{task['id']}/runs").json()) == 1
    assert github.writes == []
