"""An Escalate revises the Assessment of a Task that is triaged (ADR-0061). The same Track: the
Run records the change and carries on. Another Track: the Run ends, and the move waits At a Gate
cdeck records itself, unless the new Track is `human`.
"""

from pathlib import Path

import stand_in_claude
import yaml
from fake_git import FakeGit
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, models_given, retry_run
from test_projects import make_project
from test_run_notifications import sent
from test_track_handover import TRIAGE, described, returns, runs_of, task_of, triaging
from test_track_run import track_run
from test_web_push import register
from track_helpers import add_kinds, pick, project_of, set_track
from workflow_helpers import minimal, write_workflow
from worktree_helpers import updated

# A step that revises only what its output gives: any of kind, effort and areas.
WORK = """\
version: 1
projects: [mine]
steps:
  - id: work
    type: agent
    changes_files: false
    prompt: Work on it.
    assess:
      when: { outcome: [escalate] }
      kind: kind
      effort: effort
      areas: areas
      reason: why
    output:
      type: object
      required: [outcome, why]
      properties:
        outcome: {type: string, enum: [done, escalate]}
        kind: {type: string}
        effort: {type: string, enum: [trivial, small, large]}
        areas: {type: array, items: {type: string}}
        why: {type: string}
  - id: tell
    type: notify
    message: later
"""


def answer(client: TestClient, run_id: int, text: str, note: str = ""):
    return client.post(f"/api/runs/{run_id}/answer", json={"answer": text, "note": note})


def escalating(**output: object) -> dict:
    return {"outcome": "escalate", "why": "Bigger than it looked.", **output}


def says(claude: Path, **output: object) -> None:
    """The Agent escalates, giving only `output`'s parts."""
    lines = [stand_in_claude.init(), stand_in_claude.result(escalating(**output))]
    stand_in_claude.script(claude, lines=lines)


def triages_small_then_says(claude: Path, **output: object) -> None:
    """The Agent routes to `small`, and in the Run which that begins by itself it escalates. Both
    are given at once: that Run may have called the Agent before a test could say what it returns.
    """
    routed = {"outcome": "routed", **described("small"), "why": "It is so."}
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(), stand_in_claude.result(given)]}
            for given in (routed, escalating(**output))
        ],
    )


def working(client: TestClient, tmp_path: Path, workflows: Path, track: str = "small"):
    """A Project, and a Task on `track`, with the `work` Workflow."""
    project, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "work", WORK)
    set_track(client, task["id"], track)
    return project, task


def held(client: TestClient, task: dict, claude: Path, why: str = "Bigger than it looked.") -> dict:
    """A Run of Triage on a `trivial` Task that revises it to Effort `large`, now At a Gate."""
    set_track(client, task["id"], "trivial")
    returns(claude, "large", why, outcome="escalate")
    return finished(client, dispatched(client, task["id"], "triage")["id"])


def test_an_escalate_that_changes_the_track_holds_the_run_at_a_gate_cdeck_adds(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)

    run = held(client, task, claude)

    assert run["state"] == "at_gate"
    assert run["gate"]["answers"] == ["go", "no"]
    assert run["gate"]["step_key"] == run["steps"][-1]["key"]
    assert run["gate"]["track_change"] == {
        "from_track": "trivial",
        "to_track": "large",
        "reason": "Bigger than it looked.",
        "workflow_name": "large",
        "assessment_before": {"kind": "technical", "effort": "trivial", "areas": []},
        "assessment_after": {"kind": "technical", "effort": "large", "areas": []},
        "from_place": 1,
        "to_place": 3,
    }
    for text in ("trivial", "large", "Bigger than it looked.", "Effort large", "Effort trivial"):
        assert text in run["gate"]["message"]
    now = task_of(client, task)
    assert (now["effort"], now["assessment_source"], now["track"]) == ("trivial", "you", "trivial")
    assert [r["id"] for r in runs_of(client, task)] == [run["id"]]
    assert [o["key"] for o in run["outline"]] == ["triage", "tell"]  # the file's copy


def test_a_run_that_a_track_change_ended_before_its_merge_step_is_not_ready(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, git: FakeGit
) -> None:
    project, task = working(client, tmp_path, workflows, "small")
    git.make_repository(Path(project["working_dir"]))
    document = yaml.safe_load(WORK)
    # What a Merge step needs before it, which the Run never reaches.
    build = {"id": "build", "type": "agent", "prompt": "Build."}
    document["steps"][1:] = [build, {"id": "ship", "type": "merge"}]
    write_workflow(workflows, "work", yaml.safe_dump(document))
    updated(client, project["id"], parallel_sessions=True)
    says(claude, effort="large")
    run = finished(client, dispatched(client, task["id"], "work")["id"])
    assert run["merge_verdict"] is None  # At the Gate the Run is not over

    assert answer(client, run["id"], "no").status_code == 200

    found = get_run(client, run["id"])["merge_verdict"]
    assert (found["ready"], found["code"]) == (False, "moved_to_track")
    assert (found["ended_by_answer"], found["changed_files"]) == (True, False)


def test_go_saves_the_assessment_and_begins_the_next_run_approved_by_the_answer(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    assert answer(client, run["id"], "go").status_code == 200

    ended = get_run(client, run["id"])
    assert ended["state"] == "completed"
    assert [(s["key"], s["state"]) for s in ended["steps"]][-2:] == [
        (run["gate"]["step_key"], "succeeded"),
        ("tell", "skipped"),
    ]
    now = task_of(client, task)
    assert (now["effort"], now["assessment_source"], now["assessment_reason"]) == (
        "large",
        "escalation",
        "Bigger than it looked.",
    )
    assert (now["track"], now["assessment_run_id"]) == ("large", run["id"])
    follow = get_run(client, ended["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["track"], follow["assessment_source"]) == (
        "large",
        "large",
        "escalation",
    )
    assert follow["assessment"]["effort"] == "large"
    assert follow["approval"]["gate"] == run["gate"]["step_key"]
    assert follow["approval"]["answer"] == "go"
    assert follow["approval"]["at"] is not None
    assert follow["carried_from"]["run_id"] == run["id"]


def test_no_keeps_the_old_assessment_and_begins_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    assert answer(client, run["id"], "no").status_code == 200

    ended = get_run(client, run["id"])
    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert "stays" in ended["track_note"]
    assert (ended["track_to"], ended["track_to_reason"]) == (None, None)
    now = task_of(client, task)
    assert (now["effort"], now["assessment_source"], now["track"]) == ("trivial", "you", "trivial")
    assert [r["id"] for r in runs_of(client, task)] == [run["id"]]


def test_the_follow_on_run_begun_by_go_inherits_the_runs_model(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "trivial")
    returns(claude, "large", "Bigger than it looked.", outcome="escalate")
    run = finished(client, dispatched(client, task["id"], "triage", model="sonnet")["id"])
    assert run["state"] == "at_gate"

    assert answer(client, run["id"], "go").status_code == 200

    follow = get_run(client, get_run(client, run["id"])["follow_on"]["run_id"])
    assert follow["model"] == "sonnet"


def test_the_model_chosen_at_dispatch_carries_through_a_chain_of_follow_on_runs(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "small", TRIAGE)  # a Workflow of the Track that itself escalates
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(), stand_in_claude.result(output)]}
            for output in (
                {
                    "outcome": "routed",
                    "kind": "technical",
                    "effort": "small",
                    "areas": [],
                    "why": "One file.",
                },
                {
                    "outcome": "escalate",
                    "kind": "technical",
                    "effort": "large",
                    "areas": [],
                    "why": "Bigger than it looked.",
                },
            )
        ],
    )

    first = finished(client, dispatched(client, task["id"], "triage", model="sonnet")["id"])
    second = finished(client, get_run(client, first["id"])["follow_on"]["run_id"])

    assert (second["workflow_id"], second["state"]) == ("small", "at_gate")
    assert second["model"] == "sonnet"
    assert answer(client, second["id"], "go").status_code == 200
    third = get_run(client, get_run(client, second["id"])["follow_on"]["run_id"])
    assert (third["workflow_id"], third["carried_from"]["run_id"]) == ("large", second["id"])
    assert [first["model"], second["model"], third["model"]] == ["sonnet"] * 3
    assert {r["model_agent"] for r in (first, second, third)} == {"claude-code"}
    assert models_given(claude) == ["sonnet", "sonnet"]  # the Follow-on Run's Agent step too


def test_the_gate_offers_only_go_and_no(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    response = answer(client, run["id"], "maybe")

    assert (response.status_code, response.json()["reason"]) == (422, "answer_not_offered")
    assert get_run(client, run["id"])["state"] == "at_gate"


def test_the_gate_notifies_and_is_listed_among_runs_at_a_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    project, task = triaging(client, tmp_path, workflows)

    run = held(client, task, claude)

    assert "Gate for your Answer" in sent(push_sender)[-1]["text"]
    listed = client.get(f"/api/projects/{project['id']}/runs").json()
    assert [(r["run_id"], r["state"]) for r in listed] == [(run["id"], "at_gate")]


def test_a_reason_that_looks_like_a_reference_is_shown_as_it_is(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)

    run = held(client, task, claude, why="See {{ issue }} and {{ nothing.here }}.")

    assert "See {{ issue }} and {{ nothing.here }}." in run["gate"]["message"]
    assert run["gate"]["track_change"]["reason"] == "See {{ issue }} and {{ nothing.here }}."


def test_a_run_cancelled_at_the_track_gate_is_not_retried(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)
    cancelled = client.post(f"/api/runs/{run['id']}/cancel")
    assert cancelled.json()["state"] == "cancelled"

    response = retry_run(client, run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")


def test_a_move_down_needs_the_gate_too_as_tracks_have_no_order(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = working(client, tmp_path, workflows, "large")
    says(claude, effort="trivial", why="Just a typo.")

    run = finished(client, dispatched(client, task["id"], "work")["id"])

    assert run["state"] == "at_gate"
    assert run["gate"]["track_change"]["to_track"] == "trivial"
    assert task_of(client, task)["effort"] == "large"
    assert answer(client, run["id"], "go").status_code == 200
    assert task_of(client, task)["effort"] == "trivial"
    assert get_run(client, get_run(client, run["id"])["follow_on"]["run_id"])["workflow_id"] == (
        "trivial"
    )


def test_an_escalate_that_keeps_the_track_is_recorded_and_the_run_carries_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = working(client, tmp_path, workflows)
    says(claude, areas=["ui"], why="It touches the pages.")

    run = finished(client, dispatched(client, task["id"], "work")["id"])

    assert run["state"] == "completed"
    assert [(s["key"], s["state"]) for s in run["steps"]] == [
        ("work", "succeeded"),
        ("tell", "succeeded"),
    ]
    assert run["follow_on"] is None
    assert run["track_to"] is None
    now = task_of(client, task)
    assert (now["kind"], now["effort"], now["areas"]) == ("technical", "small", ["ui"])
    assert (now["assessment_source"], now["assessment_reason"]) == (
        "escalation",
        "It touches the pages.",
    )
    assert (now["assessment_run_id"], now["track"]) == (run["id"], "small")
    assert run["assessment_changes"] == [
        {
            "before": {"kind": "technical", "effort": "small", "areas": []},
            "after": {"kind": "technical", "effort": "small", "areas": ["ui"]},
            "reason": "It touches the pages.",
            "source": "escalation",
            "track": "small",
            "place": 2,
        }
    ]
    assert run["assessment"] == {"kind": "technical", "effort": "small", "areas": []}
    assert [r["id"] for r in runs_of(client, task)] == [run["id"]]


def test_an_escalate_gives_only_the_parts_it_revises_and_the_rest_are_kept(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = working(client, tmp_path, workflows)
    assert client.put(
        f"/api/tasks/{task['id']}/assessment",
        json={"kind": "technical", "effort": "small", "areas": ["auth", "ui"], "reason": None},
    ).is_success
    # Both efforts go to one Track, so that this only changes the Assessment.
    rules = {r["name"]: r for r in project_of(client, project["id"])["tracks"]}
    rules["small"]["efforts"] = ["trivial", "small"]
    del rules["trivial"]
    tracks = [rules[n] for n in ("human", "small", "large", "default")]
    assert client.patch(f"/api/projects/{project['id']}", json={"tracks": tracks}).is_success
    says(claude, effort="trivial", why="A typo.")

    run = finished(client, dispatched(client, task["id"], "work")["id"])

    assert run["state"] == "completed"
    now = task_of(client, task)
    assert (now["kind"], now["effort"], now["areas"]) == ("technical", "trivial", ["auth", "ui"])


def test_the_areas_an_escalate_gives_replace_the_list(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = working(client, tmp_path, workflows)
    assert client.put(
        f"/api/tasks/{task['id']}/assessment",
        json={"kind": "technical", "effort": "small", "areas": ["auth", "ui"], "reason": None},
    ).is_success
    says(claude, areas=["ui"])

    finished(client, dispatched(client, task["id"], "work")["id"])

    assert task_of(client, task)["areas"] == ["ui"]

    says(claude, areas=[])
    finished(client, dispatched(client, task["id"], "work")["id"])

    assert task_of(client, task)["areas"] == []


def test_a_kind_removed_while_an_escalate_worked_fails_the_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = working(client, tmp_path, workflows)
    add_kinds(client, project["id"], design="How the interface looks.")
    says(claude, kind="design")
    run = dispatched(client, task["id"], "work")
    with client.app.state.engine.connect() as connection:
        connection.exec_driver_sql("UPDATE project SET kinds = '[]'")
        connection.commit()

    ended = finished(client, run["id"])

    assert ended["state"] == "failed"
    [step] = [s for s in ended["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "assessment_value_removed"
    assert task_of(client, task)["assessment_source"] == "you"


def test_a_move_to_human_sets_the_assessment_and_the_label_and_needs_no_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, task = working(client, tmp_path, workflows)
    says(claude, kind="human", why="Needs a call.")

    ended = finished(client, dispatched(client, task["id"], "work")["id"])

    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert [(s["key"], s["state"]) for s in ended["steps"]] == [
        ("work", "succeeded"),
        ("tell", "skipped"),
    ]
    now = task_of(client, task)
    assert (now["kind"], now["effort"], now["track"]) == ("human", "small", "human")
    assert (now["assessment_source"], now["assessment_reason"]) == ("escalation", "Needs a call.")
    assert [(label["name"], label["origin"]) for label in now["labels"]] == [
        ("ready-for-human", "cdeck")
    ]
    text = sent(push_sender)[-1]["text"]
    assert "human" in text
    assert "Needs a call." not in text  # an Agent's words stay out of the Notification
    assert [r["id"] for r in runs_of(client, task)] == [ended["id"]]


def test_a_run_begun_by_a_carried_over_approval_that_moves_to_human_only_notifies(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "small", WORK)
    pick(client, project["id"], small="small")
    triages_small_then_says(claude, kind="human", why="Needs a call.")
    first = finished(client, track_run(client, task["id"]).json()["id"])
    second = get_run(client, first["follow_on"]["run_id"])
    assert second["carried_from"]["run_id"] == first["id"]

    ended = finished(client, second["id"])

    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert task_of(client, task)["track"] == "human"
    assert "ready-for-human" in [label["name"] for label in task_of(client, task)["labels"]]


def test_a_run_begun_by_a_carried_over_approval_that_moves_to_another_track_needs_the_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "small", WORK)
    pick(client, project["id"], small="small")
    triages_small_then_says(claude, effort="trivial", why="Smaller.")
    first = finished(client, track_run(client, task["id"]).json()["id"])
    run = finished(client, first["follow_on"]["run_id"])

    assert run["state"] == "at_gate"
    assert task_of(client, task)["effort"] == "small"
    assert answer(client, run["id"], "go").status_code == 200
    follow = get_run(client, get_run(client, run["id"])["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["approval"]["answer"]) == ("trivial", "go")


def edit_rules(client: TestClient, project: dict, edit) -> None:
    rules = {r["name"]: r for r in project_of(client, project["id"])["tracks"]}
    edit(rules)
    tracks = list(rules.values())
    assert client.patch(f"/api/projects/{project['id']}", json={"tracks": tracks}).is_success


def test_go_after_the_rules_changed_the_track_begins_nothing_and_awaits_dispatch(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)
    # Effort large now goes to the trivial Track, which comes first.
    edit_rules(client, project, lambda r: r["trivial"].update(efforts=["trivial", "large"]))

    assert answer(client, run["id"], "go").status_code == 200

    ended = get_run(client, run["id"])
    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert "rules changed" in ended["track_note"]
    assert "trivial Track" in ended["track_note"]
    assert "Dispatch" in ended["track_note"]
    now = task_of(client, task)
    assert (now["effort"], now["assessment_source"], now["track"]) == (
        "large",
        "escalation",
        "trivial",
    )
    assert now["track_awaits_dispatch"] is True
    assert [r["id"] for r in runs_of(client, task)] == [run["id"]]


def test_go_after_the_rules_changed_the_workflow_begins_nothing_and_awaits_dispatch(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)
    minimal(workflows, "other", "mine")
    pick(client, project["id"], large="other")

    assert answer(client, run["id"], "go").status_code == 200

    ended = get_run(client, run["id"])
    assert ended["follow_on"] is None
    assert "rules changed" in ended["track_note"]
    now = task_of(client, task)
    assert (now["track"], now["track_awaits_dispatch"]) == ("large", True)
    assert [r["id"] for r in runs_of(client, task)] == [run["id"]]


def test_go_after_the_rules_changed_to_the_human_track_labels_and_notifies(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    project, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)
    edit_rules(client, project, lambda r: r["large"].update(workflow="human"))
    sent_before = len(sent(push_sender))

    assert answer(client, run["id"], "go").status_code == 200

    ended = get_run(client, run["id"])
    assert ended["follow_on"] is None
    now = task_of(client, task)
    assert [label["name"] for label in now["labels"]] == ["ready-for-human"]
    assert len(sent(push_sender)) == sent_before + 1
    assert not ended["track_note"]
    assert [r["id"] for r in runs_of(client, task)] == [run["id"]]


def test_go_with_the_same_rules_begins_the_run_it_showed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)
    # An edit that changes neither the Track nor the Workflow.
    edit_rules(client, project, lambda r: r["small"].update(efforts=["small"], areas=None))

    assert answer(client, run["id"], "go").status_code == 200

    ended = get_run(client, run["id"])
    assert get_run(client, ended["follow_on"]["run_id"])["workflow_id"] == "large"
    assert task_of(client, task)["track_awaits_dispatch"] is False


def escalating_while_rules_change(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, edit, **output: object
) -> dict:
    """A Run of `work` on a `small` Task (the Track's pick is `work`) whose Agent escalates with
    `output`, the Project's rules edited by `edit` while it works. The Run once it has ended.
    """
    project, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "work", WORK)
    pick(client, project["id"], small="work")
    set_track(client, task["id"], "small")
    leave = tmp_path / "leave"
    given = {"outcome": "escalate", "why": "Bigger than it looked.", **output}
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(given)],
        linger_until=str(leave),
    )
    run = dispatched(client, task["id"], "work")
    assert (run["track"], run["track_place"]) == ("small", 2)
    edit_rules(client, project, edit)
    leave.write_text("")
    return finished(client, run["id"])


def test_an_escalate_compares_with_the_track_the_run_began_on_not_the_current_rules(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    def edit(rules: dict) -> None:
        # The old Assessment (Effort small) now goes to the trivial Track, and Effort large to the
        # small Track the Run is on.
        rules["trivial"].update(efforts=["trivial", "small"])
        rules["small"].update(efforts=["large"])

    run = escalating_while_rules_change(client, tmp_path, workflows, claude, edit, effort="large")

    assert run["state"] == "completed"
    assert run["gate"] is None
    assert run["follow_on"] is None
    assert [s["state"] for s in run["steps"]] == ["succeeded", "succeeded"]
    assert [c["after"]["effort"] for c in run["assessment_changes"]] == ["large"]


def test_an_escalate_whose_new_track_is_not_the_one_the_run_began_on_gates_from_that_track(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    def edit(rules: dict) -> None:
        # Today's rules would give the old Assessment the trivial Track.
        rules["trivial"].update(efforts=["trivial", "small"])

    run = escalating_while_rules_change(client, tmp_path, workflows, claude, edit, effort="large")

    assert run["state"] == "at_gate"
    change = run["gate"]["track_change"]
    assert (change["from_track"], change["from_place"]) == ("small", 2)
    assert (change["to_track"], change["workflow_name"]) == ("large", "large")
    assert "from the small Track to large" in run["gate"]["message"]


def test_an_escalate_that_keeps_the_runs_track_carries_on_whatever_workflow_the_rules_now_pick(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    minimal(workflows, "other", "mine")

    def edit(rules: dict) -> None:
        rules["small"].update(workflow="other")

    run = escalating_while_rules_change(client, tmp_path, workflows, claude, edit, areas=["ui"])

    assert run["state"] == "completed"
    assert run["gate"] is None
    assert run["follow_on"] is None


def test_an_escalate_cannot_set_a_kind_only_another_project_has(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = working(client, tmp_path, workflows)
    other = make_project(client, tmp_path, "other")
    add_kinds(client, other["id"], research="Reading.")
    says(claude, kind="research")

    run = finished(client, dispatched(client, task["id"], "work")["id"])

    assert run["state"] == "failed"
    assert task_of(client, task)["kind"] == "technical"
