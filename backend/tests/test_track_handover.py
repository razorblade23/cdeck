"""A Triage step whose output matches its `assess:` sets the Task's Assessment, ends its Run
Completed and hands over to one new Run of the Workflow the Project's Tracks route the Assessment
to (ADR-0026, ADR-0061).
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
from test_tasks import make_task
from test_track_run import refusal_of, track_run
from test_triggers import add, synced_project
from test_triggers import task_of as task_of_issue
from test_web_push import register
from track_helpers import pick, set_track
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
    assess:
      when: { outcome: [routed, escalate] }
      kind: kind
      effort: effort
      areas: areas
      reason: why
    output:
      type: object
      required: [outcome, kind, effort, areas, why]
      properties:
        outcome: {type: string, enum: [routed, escalate, needs_info, other]}
        kind: {type: string}
        effort: {type: string, enum: [trivial, small, large]}
        areas: {type: array, items: {type: string}}
        why: {type: string}
  - id: tell
    type: notify
    message: later
"""


def described(track: str, areas: list[str] | None = None) -> dict:
    """What a model says of a Task that `pick` routes to the Track: `trivial`, `small` and `large`
    are the Efforts of technical work, `human` is the Kind of that name, any other is a Kind.
    """
    if track in ("trivial", "small", "large"):
        return {"kind": "technical", "effort": track, "areas": areas or []}
    return {"kind": track, "effort": "small", "areas": areas or []}


def returns(
    claude: Path,
    track: str,
    why: str = "It is so.",
    outcome: str = "routed",
    areas: list[str] | None = None,
) -> None:
    output = {"outcome": outcome, **described(track, areas), "why": why}
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(output)])


AREAS = [
    {"name": "auth", "description": "Sign-in and sessions."},
    {"name": "ui", "description": "The pages."},
]


def triaging(client: TestClient, tmp_path: Path, workflows: Path) -> tuple[dict, dict]:
    """A Project with the Areas `auth` and `ui` that picks Gate-only Workflows for each Effort and
    `triage` for Triage, and an untriaged Task.
    """
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE)
    for file_id in ("trivial", "small", "large"):
        minimal(workflows, file_id, "mine")
    client.patch(f"/api/projects/{project['id']}", json={"areas": AREAS})
    pick(client, project["id"], triage="triage", trivial="trivial", small="small", large="large")
    return project, make_task(client, project["id"], "Fix it")


def task_of(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def runs_of(client: TestClient, task: dict) -> list[dict]:
    return sorted(client.get(f"/api/tasks/{task['id']}/runs").json(), key=lambda r: r["id"])


def test_triage_sets_the_assessment_ends_the_run_and_hands_over_to_the_tracks_workflow(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small", "One file.", areas=["ui"])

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
    assert (now["kind"], now["effort"], now["areas"]) == ("technical", "small", ["ui"])
    assert (now["assessment_source"], now["assessment_reason"]) == ("triage", "One file.")
    assert (now["track"], now["track_place"]) == ("small", 2)
    assert now["assessment_run_id"] == ended["id"]
    [_, follow] = runs_of(client, task)
    follow = get_run(client, follow["id"])
    assert (follow["workflow_id"], follow["state"]) == ("small", "at_gate")
    assert (follow["track"], follow["track_place"]) == ("small", 2)
    assert follow["assessment"] == {"kind": "technical", "effort": "small", "areas": ["ui"]}
    assert (follow["assessment_source"], follow["assessment_reason"]) == ("triage", "One file.")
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


def test_the_projects_rules_route_an_area_to_its_own_workflow_whatever_the_effort(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    minimal(workflows, "gated", "mine")
    rules = [
        {"name": "human", "workflow": "human", "kinds": ["human"], "efforts": None, "areas": None},
        {"name": "careful", "workflow": "gated", "kinds": None, "efforts": None, "areas": ["auth"]},
        {
            "name": "trivial",
            "workflow": "trivial",
            "kinds": None,
            "efforts": ["trivial"],
            "areas": None,
        },
        {"name": "default", "workflow": "human", "kinds": None, "efforts": None, "areas": None},
    ]
    assert client.patch(f"/api/projects/{project['id']}", json={"tracks": rules}).is_success
    returns(claude, "trivial", areas=["ui", "auth"])

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert task_of(client, task)["track"] == "careful"
    assert get_run(client, ended["follow_on"]["run_id"])["workflow_id"] == "gated"


def test_a_step_that_assesses_a_task_that_is_already_triaged_fails_until_escalate_is_built(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "large")
    returns(claude, "trivial", "Just a typo.", outcome="escalate")

    ended = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert ended["state"] == "failed"
    [step] = [s for s in ended["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "escalate_not_built"
    assert "Escalate is not built yet" in step["failure_message"]
    now = task_of(client, task)
    assert (now["effort"], now["assessment_source"], now["track"]) == ("large", "you", "large")
    assert [r["id"] for r in runs_of(client, task)] == [ended["id"]]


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

    add(client, task_of_issue(client, project, 1)["id"], "needs-triage")
    [started] = runs_of(client, task_of_issue(client, project, 1))
    first = finished(client, started["id"])

    assert first["trigger_label"] == "needs-triage"
    follow = get_run(client, first["follow_on"]["run_id"])
    assert follow["carried_from"]["run_id"] == first["id"]


def test_a_move_to_human_sets_the_label_notifies_and_begins_no_run(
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
    now = task_of(client, task)
    assert (now["track"], now["kind"]) == ("human", "human")
    assert [(label["name"], label["origin"]) for label in now["labels"]] == [
        ("ready-for-human", "cdeck")
    ]
    text = sent(push_sender)[-1]["text"]
    assert "human" in text
    assert "Needs a call." not in text  # an Agent's words stay out of the Notification
    assert now["column"] == column


def test_a_task_the_catch_all_sends_to_human_begins_no_run_either(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    pick(client, project["id"], large=None)
    returns(claude, "large", "Big.")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["follow_on"] is None
    now = task_of(client, task)
    assert (now["track"], now["effort"]) == ("default", "large")
    assert "ready-for-human" in [label["name"] for label in now["labels"]]


def test_an_unusable_workflow_still_sets_the_assessment_and_the_card_shows_why(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    (workflows / "small.yaml").unlink()
    returns(claude, "small")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["state"] == "completed"
    assert task_of(client, task)["track"] == "small"
    assert [r["id"] for r in runs_of(client, task)] == [ended["id"]]
    assert "no longer exists" in refusal_of(client, project["id"], task["id"])["refusal_reason"]


def test_a_step_that_gives_no_effort_fails_as_triage_must_give_a_kind_and_an_effort(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    text = TRIAGE.replace("      effort: effort\n      areas: areas\n", "")
    write_workflow(workflows, "triage", text)
    returns(claude, "small")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["state"] == "failed"
    [step] = [s for s in ended["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "assessment_incomplete"
    assert task_of(client, task)["kind"] is None


def test_an_asking_output_wins_over_assess(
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
    assert task_of(client, task)["kind"] is None


def test_an_output_that_does_not_match_assess_carries_on_as_before(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small", "No.", outcome="other")

    run = finished(client, track_run(client, task["id"]).json()["id"])

    assert [(s["key"], s["state"]) for s in run["steps"]] == [
        ("triage", "succeeded"),
        ("tell", "succeeded"),
    ]
    assert task_of(client, task)["kind"] is None
    assert run["track_to"] is None


def test_fails_on_wins_over_assess(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    text = TRIAGE.replace("    ask:", "    fails_on: { outcome: [routed] }\n    ask:")
    write_workflow(workflows, "triage", text)
    returns(claude, "small")

    run = finished(client, track_run(client, task["id"]).json()["id"])

    assert run["state"] == "failed"
    assert task_of(client, task)["kind"] is None


def test_a_run_begun_later_records_the_source_that_set_the_assessment(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    returns(claude, "small")
    ended = finished(client, track_run(client, task["id"]).json()["id"])
    assert task_of(client, task)["assessment_source"] == "triage"

    follow = get_run(client, ended["follow_on"]["run_id"])

    assert follow["assessment_source"] == "triage"  # the Task's source, copied as it is
    other = make_task(client, project["id"], "Fix that")
    set_track(client, other["id"], "small")

    second = track_run(client, other["id"]).json()

    assert second["assessment_source"] == "you"


def test_carrying_on_past_questions_applies_the_assessment_the_output_gives(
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


def test_accept_applies_the_assessment_the_kept_output_gives(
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
            stand_in_claude.result({"outcome": "routed", **described("small"), "why": "One file."}),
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
    assert (now["track"], now["assessment_source"]) == ("small", "triage")
    assert get_run(client, run["id"])["follow_on"] is not None
