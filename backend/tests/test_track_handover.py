"""A Triage step whose output matches its `track:` sets the Task's Track, ends its Run Completed
and hands over to one new Run of the Project's pick for the new Track (ADR-0026).
"""

from pathlib import Path

import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import approved_text, dispatched, finished, get_run
from test_asking import reply
from test_file_changing_steps import wait_until_called
from test_post_step_checks import accept, failed_step
from test_post_step_checks import parallel as parallel_project  # noqa: F401
from test_projects import make_project
from test_run_notifications import sent
from test_sync import sync
from test_tasks import make_task
from test_track_run import pick, refusal_of, set_track, track_run
from test_triggers import label, synced_project
from test_triggers import task_of as task_of_issue
from test_web_push import register
from workflow_helpers import minimal, write_workflow

TRIAGE = """\
version: 1
projects: [mine]
steps:
  - id: triage
    type: agent
    changes_files: false
    prompt: Triage it.
    ask: { when: { outcome: [needs_info] }, questions: why }
    track: { when: { outcome: [routed, escalate] }, value: size, reason: why }
    output:
      type: object
      required: [outcome, size, why]
      properties:
        outcome: {type: string, enum: [routed, escalate, needs_info, other]}
        size: {type: string, enum: [trivial, small, large, human]}
        why: {type: string}
  - id: tell
    type: notify
    message: later
"""


def returns(claude: Path, size: str, why: str = "It is so.", outcome: str = "routed") -> None:
    output = {"outcome": outcome, "size": size, "why": why}
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(output)])


def triaging(client: TestClient, tmp_path: Path, workflows: Path) -> tuple[dict, dict]:
    """A Project that picks Gate-only Workflows for each Track and `triage` for Triage, and an
    untriaged Task."""
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE)
    for file_id in ("trivial", "small", "large"):
        minimal(workflows, file_id, "mine")
    pick(client, project["id"], triage="triage", trivial="trivial", small="small", large="large")
    return project, make_task(client, project["id"], "Fix it")


def task_of(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def runs_of(client: TestClient, task: dict) -> list[dict]:
    return sorted(client.get(f"/api/tasks/{task['id']}/runs").json(), key=lambda r: r["id"])


def test_triage_sets_the_track_ends_the_run_and_hands_over_to_the_picked_workflow(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small", "One file.")

    started = track_run(client, task["id"])
    assert started.status_code == 201, started.text
    ended = finished(client, started.json()["id"])

    assert ended["state"] == "completed"
    assert ended["finished_at"] is not None
    assert [(s["key"], s["state"]) for s in ended["steps"]] == [
        ("triage", "succeeded"),
        ("tell", "skipped"),
    ]
    now = task_of(client, task)
    assert (now["track"], now["track_source"], now["track_reason"]) == (
        "small",
        "triage",
        "One file.",
    )
    assert now["track_run_id"] == ended["id"]
    [_, follow] = runs_of(client, task)
    follow = get_run(client, follow["id"])
    assert (follow["workflow_id"], follow["state"]) == ("small", "at_gate")
    assert (follow["track"], follow["track_source"], follow["track_reason"]) == (
        "small",
        "triage",
        "One file.",
    )
    assert follow["carried_from"]["run_id"] == ended["id"]
    assert get_run(client, ended["id"])["follow_on"]["run_id"] == follow["id"]
    assert (ended["track_to"], ended["track_to_reason"]) == ("small", "One file.")


def test_the_follow_on_run_inherits_the_model_the_run_on_the_track_was_given(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small")

    ended = finished(client, track_run(client, task["id"], "sonnet").json()["id"])

    assert ended["model"] == "sonnet"
    [_, follow] = runs_of(client, task)
    assert get_run(client, follow["id"])["model"] == "sonnet"


def test_a_follow_on_run_holds_the_issue_text_of_the_run_it_follows(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_workflow(workflows, "triage", TRIAGE)
    for file_id in ("trivial", "small", "large"):
        minimal(workflows, file_id, "mine")
    pick(client, project["id"], triage="triage", small="small")
    task = task_of_issue(client, project, 1)
    returns(claude, "small")
    text = approved_text("issue 1")
    ended = finished(client, dispatched(client, task["id"], "triage", text)["id"])

    follow = get_run(client, ended["follow_on"]["run_id"])

    assert (follow["issue_number"], follow["task_title"]) == (1, "issue 1")
    assert follow["carried_from"]["run_id"] == ended["id"]


def test_a_move_down_begins_a_run_of_the_new_tracks_pick_with_source_escalation(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "large")
    returns(claude, "trivial", "Just a typo.", outcome="escalate")

    ended = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert ended["state"] == "completed"
    now = task_of(client, task)
    assert (now["track"], now["track_source"]) == ("trivial", "escalation")
    follow = get_run(client, ended["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["track"], follow["track_source"]) == (
        "trivial",
        "trivial",
        "escalation",
    )
    assert (ended["track"], ended["track_to"]) == ("large", "trivial")


def test_a_trigger_begun_triage_run_carries_its_approval_over_too(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_workflow(
        workflows, "triage", TRIAGE.replace("steps:", "trigger: {label: needs-triage}\nsteps:", 1)
    )
    minimal(workflows, "small", "mine")
    pick(client, project["id"], triage="triage", small="small")
    returns(claude, "small")
    label(github, 1, "needs-triage")

    sync(client, project["id"])
    [started] = runs_of(client, task_of_issue(client, project, 1))
    first = finished(client, started["id"])

    assert first["trigger_label"] == "needs-triage"
    follow = get_run(client, first["follow_on"]["run_id"])
    assert follow["carried_from"]["run_id"] == first["id"]


def test_a_move_to_human_sets_the_track_notifies_and_begins_no_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, task = triaging(client, tmp_path, workflows)
    column = task_of(client, task)["column"]
    returns(claude, "human", "Needs a call.")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert [(r["id"]) for r in runs_of(client, task)] == [ended["id"]]
    assert task_of(client, task)["track"] == "human"
    text = sent(push_sender)[-1]["text"]
    assert "human" in text
    assert "Needs a call." not in text  # an Agent's words stay out of the Notification
    assert task_of(client, task)["column"] == column


def test_a_move_to_the_track_the_task_already_has_begins_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "small", "by hand")
    returns(claude, "small", "Same.", outcome="escalate")

    ended = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert ended["state"] == "completed"
    assert [r["id"] for r in runs_of(client, task)] == [ended["id"]]
    now = task_of(client, task)
    assert (now["track_source"], now["track_reason"]) == ("override", "by hand")


def test_an_unusable_pick_still_changes_the_track_and_the_card_shows_why(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    pick(client, project["id"], small=None)
    returns(claude, "small")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["state"] == "completed"
    assert task_of(client, task)["track"] == "small"
    assert [r["id"] for r in runs_of(client, task)] == [ended["id"]]
    assert refusal_of(client, project["id"], task["id"])["refusal_reason"].startswith(
        "The small Track has no Workflow"
    )


def test_an_asking_output_wins_over_track(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = TRIAGE.replace(
        "when: { outcome: [routed, escalate] }", "when: { outcome: [routed, escalate, needs_info] }"
    )
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", text)
    returns(claude, "small", "Which one?", outcome="needs_info")

    run = finished(client, track_run(client, task["id"]).json()["id"])

    assert run["state"] == "asking"
    assert task_of(client, task)["track"] is None


def test_an_output_that_does_not_match_track_carries_on_as_before(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small", "No.", outcome="other")

    run = finished(client, track_run(client, task["id"]).json()["id"])

    assert [(s["key"], s["state"]) for s in run["steps"]] == [
        ("triage", "succeeded"),
        ("tell", "succeeded"),
    ]
    assert task_of(client, task)["track"] is None
    assert run["track_to"] is None


def test_fails_on_wins_over_track(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    text = TRIAGE.replace("    ask:", "    fails_on: { outcome: [routed] }\n    ask:")
    write_workflow(workflows, "triage", text)
    returns(claude, "small")

    run = finished(client, track_run(client, task["id"]).json()["id"])

    assert run["state"] == "failed"
    assert task_of(client, task)["track"] is None


def test_a_run_begun_on_a_track_a_run_set_records_the_source_that_set_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    pick(client, project["id"], small=None, trivial=None)
    returns(claude, "small")
    finished(client, track_run(client, task["id"]).json()["id"])
    assert task_of(client, task)["track_source"] == "triage"
    pick(client, project["id"], small="small")

    first = track_run(client, task["id"]).json()

    assert first["track_source"] == "triage"  # the Task's source, copied as it is
    other = make_task(client, project["id"], "Fix that")
    set_track(client, other["id"], "large")
    returns(claude, "trivial", "Typo.", outcome="escalate")
    finished(client, dispatched(client, other["id"], "triage")["id"])
    assert task_of(client, other)["track_source"] == "escalation"
    pick(client, project["id"], trivial="trivial")

    second = track_run(client, other["id"]).json()

    assert second["track_source"] == "escalation"


def test_a_run_begun_on_a_track_you_set_records_override(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "small")

    run = track_run(client, task["id"]).json()

    assert run["track_source"] == "override"


def test_carrying_on_past_questions_applies_the_track_the_output_names(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = TRIAGE.replace(
        "when: { outcome: [routed, escalate] }", "when: { outcome: [routed, escalate, needs_info] }"
    )
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", text)
    returns(claude, "small", "Which one?", outcome="needs_info")
    asking = finished(client, track_run(client, task["id"]).json()["id"])
    assert asking["state"] == "asking"

    done = reply(client, asking, "carry_on").json()

    assert done["state"] == "completed"
    assert [(s["key"], s["state"]) for s in done["steps"]] == [
        ("triage", "succeeded"),
        ("tell", "skipped"),
    ]
    assert task_of(client, task)["track"] == "small"
    assert get_run(client, done["id"])["follow_on"] is not None


def test_accept_applies_the_track_the_kept_output_names(
    client: TestClient,
    git: FakeGit,
    parallel_project: dict,  # noqa: F811
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    name = parallel_project["name"]
    text = TRIAGE.replace("projects: [mine]", f"projects: [{name}]").replace(
        "    changes_files: false\n", ""
    )
    write_workflow(workflows, "triage", text)
    minimal(workflows, "small", name)
    pick(client, parallel_project["id"], triage="triage", small="small")
    task = make_task(client, parallel_project["id"])
    gate = tmp_path / "gate"
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(),
            stand_in_claude.result({"outcome": "routed", "size": "small", "why": "One file."}),
        ],
        wait_for=str(gate),
    )
    run = dispatched(client, task["id"], "triage")
    wait_until_called(claude)
    git.make_tag(tmp_path / "repository", "v1")
    gate.touch()
    run = finished(client, run["id"])
    assert failed_step(run)["failure_reason"] == "refs_changed"

    assert accept(client, run["id"]).status_code == 200

    done = finished(client, run["id"])
    assert done["state"] == "completed"
    assert [s["state"] for s in done["steps"]] == ["succeeded", "skipped"]
    now = client.get(f"/api/tasks/{task['id']}").json()
    assert (now["track"], now["track_source"]) == ("small", "triage")
    assert get_run(client, run["id"])["follow_on"] is not None
