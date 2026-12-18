"""Tracks you add in Settings (ADR-0043): the list, what Triage is offered, when a Run's move
needs your go, and when a Track can be removed.
"""

import json
from pathlib import Path

import pytest
import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run
from test_projects import make_project
from test_tasks import make_task
from test_track_handover import TRIAGE, returns, task_of
from test_track_run import pick, set_track, track_run
from workflow_helpers import minimal, write_workflow

from cdeck.board import tracks
from cdeck.workflows.track_changes import offering_tracks

AGENT = {"X-Cdeck-Author": "agent"}
# The Triage of test_track_handover, its Track field a text field cdeck fills in.
OPEN_TRIAGE = TRIAGE.replace(
    "size: {type: string, enum: [trivial, small, large, human]}", "size: {type: string}"
).replace("prompt: Triage it.", "prompt: 'Triage it. {{ tracks }}'")


def add(client: TestClient, name: str, in_order: bool = False, after: str | None = None, **kw):
    place = {"in_order": in_order, "after": after}
    body = {"name": name, "description": kw.get("description", f"For {name}."), "place": place}
    return client.post("/api/tracks", json=body, headers=kw.get("headers"))


def names(client: TestClient) -> list[str]:
    return [t["name"] for t in client.get("/api/tracks").json()]


def project_with(client: TestClient, tmp_path: Path, workflows: Path, *extra: str) -> dict:
    """Project `mine`, with the open Triage and a Gate-only Workflow picked for every Track."""
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", OPEN_TRIAGE)
    picks = {"triage": "triage"}
    for name in ("trivial", "small", "large", *extra):
        minimal(workflows, name, "mine")
        picks[name] = name
    assert pick(client, project["id"], **picks).status_code == 200
    return project


# --- The list -------------------------------------------------------------------------------


def test_there_are_four_built_in_tracks_at_first(client: TestClient) -> None:
    listed = client.get("/api/tracks").json()

    assert [(t["name"], t["in_order"], t["built_in"]) for t in listed] == [
        ("trivial", True, True),
        ("small", True, True),
        ("large", True, True),
        ("human", False, True),
    ]
    assert all(t["description"] for t in listed)


def test_an_added_track_takes_its_place_with_human_last(client: TestClient) -> None:
    assert add(client, "design").status_code == 201
    assert add(client, "medium", in_order=True, after="small").status_code == 201
    assert add(client, "tiny", in_order=True).status_code == 201

    assert names(client) == ["tiny", "trivial", "small", "medium", "large", "design", "human"]


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("small", "track_name_taken"),
        ("triage", "track_name_invalid"),
        ("untriaged", "track_name_invalid"),
        ("9lives", "track_name_invalid"),
        ("has space", "track_name_invalid"),
        ("a" * 25, "track_name_invalid"),
    ],
)
def test_a_name_that_is_taken_or_not_allowed_is_refused(
    client: TestClient, name: str, reason: str
) -> None:
    response = add(client, name)

    assert (response.status_code, response.json()["reason"]) == (422, reason)


def test_a_name_is_turned_lowercase(client: TestClient) -> None:
    assert add(client, "Design").json()["name"] == "design"


@pytest.mark.parametrize(
    ("description", "reason"),
    [(" ", "track_description_empty"), ("x" * 301, "track_description_too_long")],
)
def test_a_description_that_is_empty_or_too_long_is_refused(
    client: TestClient, description: str, reason: str
) -> None:
    response = add(client, "design", description=description)

    assert (response.status_code, response.json()["reason"]) == (422, reason)


def test_a_built_in_track_may_change_only_its_description(client: TestClient) -> None:
    changed = client.put("/api/tracks/small", json={"description": "A  brief\nfirst."})
    moved = client.put("/api/tracks/small", json={"description": "x", "place": {"in_order": False}})

    assert changed.json()["description"] == "A brief first."
    assert (moved.status_code, moved.json()["reason"]) == (422, "track_built_in")
    removed = client.delete("/api/tracks/human")
    assert (removed.status_code, removed.json()["reason"]) == (409, "track_built_in")


def test_an_added_track_may_change_its_place(client: TestClient) -> None:
    add(client, "design")

    edited = client.put(
        "/api/tracks/design",
        json={"description": "Looks.", "place": {"in_order": True, "after": "trivial"}},
    )

    assert edited.status_code == 200, edited.text
    assert names(client) == ["trivial", "design", "small", "large", "human"]


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        ("POST", "/api/tracks", {"name": "x", "description": "y", "place": {"in_order": False}}),
        ("PUT", "/api/tracks/small", {"description": "y"}),
        ("DELETE", "/api/tracks/small", None),
    ],
)
def test_an_agent_may_not_change_the_tracks(
    client: TestClient, method: str, url: str, body: dict | None
) -> None:
    response = client.request(method, url, json=body, headers=AGENT)

    assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")


# --- Picks and what Triage is offered -------------------------------------------------------


def test_an_added_track_is_picked_in_the_project_and_its_removal_clears_the_pick(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    add(client, "design")
    project = project_with(client, tmp_path, workflows, "design")
    assert client.get("/api/tracks").json()[3]["picked"] is True

    assert client.delete("/api/tracks/design").status_code == 204

    [listed] = client.get("/api/projects").json()
    assert "design" not in listed["track_workflows"]
    assert listed["id"] == project["id"]


def test_a_pick_for_a_track_that_is_not_there_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    minimal(workflows, "flow", "mine")

    response = pick(client, project["id"], design="flow")

    assert (response.status_code, response.json()["reason"]) == (422, "track_unknown")


def test_the_attempt_is_given_the_offered_tracks_in_the_field_track_value_names() -> None:
    schema = {
        "type": "object",
        "properties": {"size": {"type": "string"}, "why": {"type": "string"}},
    }
    track = {"when": {}, "value": "size", "reason": "why"}

    given = offering_tracks(schema, track, ["trivial", "design", "human"])

    assert given["properties"]["size"]["enum"] == ["trivial", "design", "human"]
    assert "enum" not in schema["properties"]["size"]  # the Run's copy is left as it was
    written = {**schema, "properties": {"size": {"enum": ["small", "gone"]}}}
    assert offering_tracks(written, track, ["small"])["properties"]["size"]["enum"] == ["small"]


def test_triage_chooses_an_added_track_and_its_workflow_begins_without_a_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    add(client, "design", description="How the interface looks.")
    project = project_with(client, tmp_path, workflows, "design")
    task = make_task(client, project["id"], "Make it prettier")
    returns(claude, "design", "About the look.")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["state"] == "completed"
    assert task_of(client, task)["track"] == "design"
    follow = get_run(client, ended["follow_on"]["run_id"])
    assert follow["workflow_id"] == "design"
    given = json.dumps(stand_in_claude.calls(claude))
    assert "design: How the interface looks." in given


def test_a_project_without_a_pick_is_not_offered_the_added_track(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    add(client, "design", description="How the interface looks.")
    project = project_with(client, tmp_path, workflows)
    task = make_task(client, project["id"], "Make it prettier")
    returns(claude, "design", "About the look.")

    ended = finished(client, track_run(client, task["id"]).json()["id"])

    assert ended["state"] == "failed"  # its output names a Track it was not offered
    assert task_of(client, task)["track"] is None
    assert "How the interface looks." not in json.dumps(stand_in_claude.calls(claude))


def test_a_track_removed_while_the_step_worked_fails_the_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    add(client, "design")
    project = project_with(client, tmp_path, workflows, "design")
    task = make_task(client, project["id"], "Make it prettier")
    returns(claude, "design")
    run = track_run(client, task["id"]).json()
    # Removed behind the API's back, which would refuse nothing here: no Task is on it yet.
    with client.app.state.engine.connect() as connection:
        connection.exec_driver_sql("UPDATE appsetting SET value = NULL WHERE key = 'tracks'")
        connection.commit()

    ended = finished(client, run["id"])

    assert ended["state"] == "failed"
    [step] = [s for s in ended["steps"] if s["state"] == "failed"]
    assert step["failure_message"] == (
        "The Track design was removed while this Run worked. Retry the step."
    )


# --- When a Run's move needs your go --------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "after", "gate"),
    [
        (None, "design", False),
        ("small", "design", True),
        ("design", "small", True),
        ("design", "human", False),
        ("human", "design", True),
        ("small", "medium", True),
        ("medium", "large", True),
        ("medium", "small", False),
        ("large", "medium", False),
        ("trivial", "human", False),
        ("small", "large", True),
        ("large", "trivial", False),
    ],
)
def test_which_moves_need_your_go(before: str | None, after: str, gate: bool) -> None:
    listed = [
        tracks.TrackEntry("trivial", "-", True),
        tracks.TrackEntry("small", "-", True),
        tracks.TrackEntry("medium", "-", True),
        tracks.TrackEntry("large", "-", True),
        tracks.TrackEntry("design", "-", False),
        tracks.TrackEntry("human", "-", False),
    ]

    assert tracks.move_needs_go(listed, before, after) is gate


@pytest.mark.parametrize(
    ("before", "after", "state"),
    [
        ("small", "design", "at_gate"),
        ("design", "small", "at_gate"),
        ("design", "human", "completed"),
    ],
)
def test_a_run_moving_to_or_from_a_track_apart_waits_at_the_gate_but_not_for_human(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    before: str,
    after: str,
    state: str,
) -> None:
    add(client, "design")
    project = project_with(client, tmp_path, workflows, "design")
    task = make_task(client, project["id"], "Fix it")
    set_track(client, task["id"], before)
    returns(claude, after, outcome="escalate")

    run = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert run["state"] == state
    assert task_of(client, task)["track"] == (before if state == "at_gate" else after)


def test_an_added_track_in_the_order_counts_for_a_move_up(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    add(client, "medium", in_order=True, after="small")
    project = project_with(client, tmp_path, workflows, "medium")
    task = make_task(client, project["id"], "Fix it")
    set_track(client, task["id"], "small")
    returns(claude, "medium", outcome="escalate")

    run = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert run["state"] == "at_gate"
    assert run["gate"]["track_change"]["to_track"] == "medium"


# --- Removal --------------------------------------------------------------------------------


def test_removal_is_refused_while_tasks_are_on_the_track_and_names_them(
    client: TestClient, tmp_path: Path
) -> None:
    add(client, "design")
    project = make_project(client, tmp_path, "mine")
    ids = [make_task(client, project["id"], f"T{n}")["id"] for n in range(5)]
    for task_id in ids:
        set_track(client, task_id, "design")

    response = client.delete("/api/tracks/design")

    assert (response.status_code, response.json()["reason"]) == (409, "track_in_use")
    assert response.json()["message"].startswith(
        f"Can't remove it: T-{ids[0]}, T-{ids[1]}, T-{ids[2]} and 2 more are on this Track."
    )
    assert "design" in names(client)


def test_removal_is_refused_while_an_unfinished_run_would_move_a_task_to_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    add(client, "design")
    project = project_with(client, tmp_path, workflows, "design")
    task = make_task(client, project["id"], "Fix it")
    set_track(client, task["id"], "small")
    returns(claude, "design", outcome="escalate")
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert run["state"] == "at_gate"

    response = client.delete("/api/tracks/design")

    assert response.status_code == 409
    assert f"Run #{run['id']} is on this Track" in response.json()["message"]


def test_the_warning_names_a_picked_track_the_triage_file_leaves_out(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    add(client, "design")
    project = project_with(client, tmp_path, workflows, "design")
    url = f"/api/projects/{project['id']}/tracks-left-out"
    assert client.get(url).json() == {"tracks": []}

    write_workflow(workflows, "triage", TRIAGE)  # its `enum` lists the four built-in Tracks

    assert client.get(url).json() == {"tracks": ["design"]}
