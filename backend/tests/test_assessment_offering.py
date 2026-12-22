"""What Triage is offered (ADR-0061): `{{ kinds }}` and `{{ areas }}`, the `enum`s cdeck fills in
as an Attempt starts, a hand-written `enum` that narrows them, a value removed while a Step ran,
and what a Run records of the Assessment and the Track as it begins.
"""

import json
from pathlib import Path

import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import attempt_directory, dispatched, finished, get_run, retry_run
from test_projects import make_project
from test_tasks import make_task
from test_track_handover import TRIAGE, returns, task_of, triaging
from test_track_run import track_run
from test_workflow_validation import only_entry
from track_helpers import add_kinds, pick, set_track
from workflow_helpers import write_workflow

from cdeck.workflows import records
from cdeck.workflows.track_changes import offering

PROMPTED = TRIAGE.replace("prompt: Triage it.", "prompt: 'Kinds: {{ kinds }} Areas: {{ areas }}'")


def request_of(run: dict) -> dict:
    return records.read_json(attempt_directory(run), "request.json")


def test_the_attempt_is_given_every_kind_and_every_area_in_the_fields_assess_names() -> None:
    schema = {
        "type": "object",
        "properties": {
            "kind": {"type": "string"},
            "effort": {"type": "string", "enum": ["small", "large"]},
            "areas": {"type": "array", "items": {"type": "string"}},
        },
    }
    assess = {"when": {}, "kind": "kind", "effort": "effort", "areas": "areas", "reason": "why"}

    given = offering(schema, assess, ["technical", "human", "design"], ["auth", "ui"])

    assert given["properties"]["kind"]["enum"] == ["technical", "human", "design"]
    assert given["properties"]["areas"]["items"]["enum"] == ["auth", "ui"]
    assert given["properties"]["effort"] == schema["properties"]["effort"]
    assert "enum" not in schema["properties"]["kind"]  # the Run's copy is left as it was
    assert "enum" not in schema["properties"]["areas"]["items"]


def test_a_hand_written_enum_keeps_its_order_less_a_value_removed_since() -> None:
    schema = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["design", "technical", "gone"]},
            "areas": {"type": "array", "items": {"type": "string", "enum": ["ui", "gone", "auth"]}},
        },
    }
    assess = {"when": {}, "kind": "kind", "areas": "areas", "reason": "why"}

    given = offering(schema, assess, ["technical", "design"], ["auth", "ui"])

    assert given["properties"]["kind"]["enum"] == ["design", "technical"]
    assert given["properties"]["areas"]["items"]["enum"] == ["ui", "auth"]


def test_a_project_with_no_areas_is_offered_an_empty_list_only() -> None:
    schema = {
        "type": "object",
        "properties": {"areas": {"type": "array", "items": {"type": "string"}}},
    }
    assess = {"when": {}, "areas": "areas", "reason": "why"}

    given = offering(schema, assess, ["technical"], [])

    assert given["properties"]["areas"]["maxItems"] == 0
    assert "enum" not in given["properties"]["areas"]["items"]


def test_a_step_without_assess_is_given_its_schema_as_it_is() -> None:
    schema = {"type": "object", "properties": {"kind": {"type": "string"}}}

    assert offering(schema, None, ["technical"], ["ui"]) is schema


def test_triage_is_told_the_kinds_and_areas_and_its_attempt_is_given_their_names(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    add_kinds(client, project["id"], design="How the interface looks.")
    write_workflow(workflows, "triage", PROMPTED)
    returns(claude, "design", "About the look.", areas=["ui"])

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    [call] = stand_in_claude.calls(claude)
    given = json.dumps(call)
    assert "design: How the interface looks." in given
    assert "auth: Sign-in and sessions." in given and "ui: The pages." in given
    schema = request_of(get_run(client, ended["id"]))["output_schema"]["properties"]
    assert schema["kind"]["enum"] == ["technical", "human", "design"]
    assert schema["areas"]["items"]["enum"] == ["auth", "ui"]
    assert task_of(client, task)["kind"] == "design"


def test_triage_is_neither_offered_nor_can_set_a_kind_only_another_project_has(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    other = make_project(client, tmp_path, "other")
    add_kinds(client, other["id"], research="Looking things up.")
    write_workflow(workflows, "triage", PROMPTED)
    returns(claude, "research", "Needs reading.")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["state"] == "failed"
    assert "research" not in json.dumps(stand_in_claude.calls(claude))
    schema = request_of(get_run(client, ended["id"]))["output_schema"]["properties"]
    assert schema["kind"]["enum"] == ["technical", "human"]
    assert task_of(client, task)["kind"] is None


def test_a_file_of_two_projects_is_offered_each_runs_own_kinds_of_its_enum(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    mine, task = triaging(client, tmp_path, workflows)
    other = make_project(client, tmp_path, "other")
    add_kinds(client, mine["id"], design="Looks.")
    add_kinds(client, other["id"], research="Reading.")
    shared = TRIAGE.replace("projects: [mine]", "projects: [mine, other]").replace(
        "kind: {type: string}", "kind: {type: string, enum: [design, research, technical]}"
    )
    write_workflow(workflows, "shared", shared)
    returns(claude, "small")

    offered = {}
    for project, each in ((mine, task), (other, make_task(client, other["id"]))):
        run = dispatched(client, each["id"], "shared")
        finished(client, run["id"])
        schema = request_of(get_run(client, run["id"]))["output_schema"]["properties"]
        offered[project["name"]] = schema["kind"]["enum"]

    assert offered == {"mine": ["design", "technical"], "other": ["research", "technical"]}


def test_a_kind_not_in_a_rule_is_still_offered_and_the_catch_all_handles_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    add_kinds(client, project["id"], design="How the interface looks.")
    pick(client, project["id"], trivial=None, small=None, large=None)  # only the fixed rules left
    returns(claude, "design", "About the look.")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["follow_on"] is None  # the catch-all sends it to human
    assert task_of(client, task)["track"] == "default"


def test_a_hand_written_enum_narrows_what_the_attempt_is_offered(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    add_kinds(client, project["id"], design="How the interface looks.")
    narrow = TRIAGE.replace("kind: {type: string}", "kind: {type: string, enum: [technical]}")
    write_workflow(workflows, "triage", narrow)
    returns(claude, "small")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    schema = request_of(get_run(client, ended["id"]))["output_schema"]["properties"]
    assert schema["kind"]["enum"] == ["technical"]


def test_a_kind_removed_while_the_step_worked_fails_the_step_and_it_can_be_retried(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    add_kinds(client, project["id"], design="How the interface looks.")
    returns(claude, "design", "About the look.")
    run = track_run(client, task["id"]).json()
    # Removed behind the API's back, which would refuse nothing here: no Task has it yet.
    with client.app.state.engine.connect() as connection:
        connection.exec_driver_sql("UPDATE project SET kinds = '[]'")
        connection.commit()

    ended = finished(client, run["id"])

    assert ended["state"] == "failed"
    [step] = [s for s in ended["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "assessment_value_removed"
    assert step["failure_message"] == (
        "the Kind design was removed while this Run worked. Retry the step."
    )
    assert task_of(client, task)["kind"] is None
    returns(claude, "small", "One file.")
    retried = retry_run(client, run["id"])
    assert retried.status_code == 200, retried.text
    assert finished(client, run["id"])["state"] == "completed"
    assert task_of(client, task)["kind"] == "technical"


def test_an_area_removed_while_the_step_worked_fails_the_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    returns(claude, "small", "One file.", areas=["ui"])
    run = track_run(client, task["id"]).json()
    with client.app.state.engine.connect() as connection:
        connection.exec_driver_sql("UPDATE project SET areas = '[]'")
        connection.commit()

    ended = finished(client, run["id"])

    assert ended["state"] == "failed"
    [step] = [s for s in ended["steps"] if s["state"] == "failed"]
    assert step["failure_reason"] == "assessment_value_removed"
    assert "the Area ui was removed" in step["failure_message"]


def test_a_task_that_is_untriaged_is_not_told_an_assessment_in_its_text(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(
        workflows, "triage", TRIAGE.replace("prompt: Triage it.", "prompt: '{{ task }}'")
    )
    returns(claude, "small")

    finished(client, track_run(client, task["id"]).json()["id"])

    assert "Assessment:" not in json.dumps(stand_in_claude.calls(claude))


def test_task_shows_the_assessment_and_the_track_to_the_run_that_begins_on_a_triaged_task(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "small")
    assert client.put(
        f"/api/tasks/{task['id']}/assessment",
        json={"kind": "technical", "effort": "small", "areas": ["ui", "auth"]},
    ).is_success
    write_workflow(
        workflows,
        "show",
        TRIAGE.replace("prompt: Triage it.", "prompt: '{{ task }}'").replace(
            "      reason: why\n", "      reason: why\n    fails_on: { outcome: [routed] }\n", 1
        ),
    )
    returns(claude, "small", outcome="other")

    finished(client, dispatched(client, task["id"], "show")["id"])

    [call] = stand_in_claude.calls(claude)
    assert "Assessment: Kind technical, Effort small, Areas auth, ui. Track: small." in json.dumps(
        call
    )


def test_a_run_keeps_the_track_it_began_under_when_the_rules_change_later(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "small")
    started = track_run(client, task["id"]).json()
    assert (started["track"], started["track_place"]) == ("small", 2)

    pick(client, project["id"], small=None)  # the rule goes: the Task now routes to the catch-all

    assert task_of(client, task)["track"] == "default"
    run = get_run(client, started["id"])
    assert (run["track"], run["track_place"], run["workflow_id"]) == ("small", 2, "small")
    assert run["assessment"] == {"kind": "technical", "effort": "small", "areas": []}
    assert run["state"] == "at_gate"


def test_a_workflow_that_names_tracks_is_refused_where_it_lists_them_by_hand(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = only_entry(
        client, tmp_path, workflows, TRIAGE.replace("prompt: Triage it.", "prompt: '{{ tracks }}'")
    )

    assert entry["usable"] is False
    assert "{{ tracks }}" in entry["unusable_reason"]
    assert "`kinds`" in entry["unusable_reason"] and "`areas`" in entry["unusable_reason"]
