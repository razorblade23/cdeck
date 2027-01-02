"""What a Run holds and shows of a Task's Notes: number, Category and Superseded mark (ADR-0084)."""

from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fastapi.testclient import TestClient
from run_helpers import dispatch, dispatched, finished
from sqlmodel import Session
from test_agent_step_runs import succeeds
from test_local_task_workflows import (
    GATE_THEN_AGENT,
    TASK_TEXT,
    local_task,
    note,
    prompt_of,
    shown,
)
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

from cdeck import note_category
from cdeck.workflows import files, rendering, starting_points
from cdeck.workflows.models import Run


def mark(client: TestClient, note_id: int, **body) -> None:
    response = client.patch(f"/api/notes/{note_id}/mark", json=body)
    assert response.status_code == 200, response.text


def note_ids(client: TestClient, task_id: int) -> list[int]:
    return [n["id"] for n in client.get(f"/api/tasks/{task_id}/notes").json()]


def held_notes(client: TestClient, run_id: int) -> list[dict]:
    with Session(client.app.state.engine) as db:
        run = db.get(Run, run_id)
        assert run is not None
        return run.task_notes or []


def text_changed(client: TestClient, run_id: int) -> bool:
    return client.get(f"/api/runs/{run_id}/text-change").json()["changed"]


def test_task_gives_numbers_and_categories_and_says_how_many_are_superseded(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    note(client, task["id"], "the old spec")
    note(client, task["id"], "the new spec")
    old, new = note_ids(client, task["id"])
    mark(client, old, category="spec", superseded_by_note_id=new)
    mark(client, new, category="spec")
    write_workflow(workflows, "triage", TASK_TEXT, projects="mine")
    seen = shown(client, task["id"])

    assert [(n["id"], n["category"], n["superseded_by"]) for n in seen["notes"]] == [
        (old, "spec", f"Note {new}"),
        (new, "spec", None),
    ]
    finished(client, dispatched(client, task["id"], "triage")["id"])
    prompt = prompt_of(claude)
    assert f"Note {new} (spec) by the user:\nthe new spec" in prompt
    assert "the old spec" not in prompt
    assert "Not shown: 1 superseded" in prompt


@pytest.mark.parametrize("change", ["category", "mark"])
def test_dispatch_is_refused_if_a_category_or_mark_changed_since_it_was_shown(
    client: TestClient, tmp_path: Path, workflows: Path, change: str
) -> None:
    task = local_task(client, tmp_path)
    note(client, task["id"], "one")
    [one] = note_ids(client, task["id"])
    other = make_task(client, task["project_id"], "Replaces it")
    write_workflow(workflows, "triage", TASK_TEXT, projects="mine")
    seen = shown(client, task["id"])
    body = {"category": "brief"} if change == "category" else {"superseded_by_task_id": other["id"]}
    mark(client, one, **body)

    response = dispatch(client, task["id"], "triage", seen)

    assert (response.status_code, response.json()["reason"]) == (409, "issue_changed")
    if change == "mark":
        [now] = shown(client, task["id"])["notes"]
        assert now["superseded_by"] == f"T-{other['number']}"


def test_a_change_after_the_run_began_leaves_what_it_holds(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    note(client, task["id"], "one")
    [one] = note_ids(client, task["id"])
    write_workflow(workflows, "triage", GATE_THEN_AGENT, projects="mine")
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert text_changed(client, run["id"]) is False

    mark(client, one, category="decision")

    assert held_notes(client, run["id"])[0]["category"] is None
    assert text_changed(client, run["id"]) is True


def test_a_run_holding_only_authors_and_texts_runs_on_and_is_not_taken_for_changed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    note(client, task["id"], "one")
    [one] = note_ids(client, task["id"])
    write_workflow(workflows, "triage", GATE_THEN_AGENT, projects="mine")
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    with Session(client.app.state.engine) as db:
        stored = db.get(Run, run["id"])
        stored.task_notes = [{"author": "user", "text": "one"}]
        db.commit()
    mark(client, one, category="spec")

    assert text_changed(client, run["id"]) is False
    answered = client.post(f"/api/runs/{run['id']}/answer", json={"answer": "go"})
    assert answered.status_code == 200, answered.text
    finished(client, run["id"])
    assert "Note by the user:\none" in prompt_of(claude)

    note(client, task["id"], "two")
    assert text_changed(client, run["id"]) is True


NOTES = [
    {"id": 1, "author": "agent", "text": "S", "category": "spec", "superseded_by": None},
    {"id": 2, "author": "agent", "text": "R1", "category": "report", "superseded_by": None},
    {"id": 3, "author": "agent", "text": "R2", "category": "report", "superseded_by": None},
    {"id": 4, "author": "user", "text": "Mine", "category": "report", "superseded_by": None},
    {"id": 5, "author": "cdeck", "text": "Carried", "category": "carry-over"},
    {"id": 6, "author": "agent", "text": "Plain", "category": None, "superseded_by": None},
    {"id": 7, "author": "user", "text": "Old", "category": "spec", "superseded_by": "T-3"},
]


def test_a_filter_keeps_your_notes_and_carry_over_notes_and_counts_the_rest() -> None:
    text = rendering.task_text("Task T-1", "t", None, NOTES, None, categories=["brief"])

    assert "Mine" in text and "Carried" in text
    assert not any(f"\n{gone}" in text for gone in ("S", "R1", "R2", "Plain", "Old"))
    assert text.endswith("Not shown: 1 spec, 2 reports, 1 plain Note, 1 superseded")


TRIAGE_NOTES = [
    {"id": 1, "author": "cdeck", "text": "Looks like the parser.", "category": "triage"},
    {"id": 2, "author": "agent", "text": "Built.", "category": "report"},
]


def test_a_triage_note_is_headed_as_a_first_look_to_be_checked() -> None:
    text = rendering.task_text("Task T-1", "t", None, TRIAGE_NOTES, None)

    assert (
        "Note 1 (triage) by cdeck. Triage's first look, to be checked, not fact:\n"
        "Looks like the parser." in text
    )
    assert "Note 2 (report) by an Agent:\nBuilt." in text


@pytest.mark.parametrize(
    ("categories", "given", "not_shown"),
    [
        (["triage"], True, "Not shown: 1 report"),
        (["report"], False, "Not shown: 1 triage Note"),
    ],
)
def test_a_filter_passes_triage_notes_or_leaves_them_out(
    categories: list[str], given: bool, not_shown: str
) -> None:
    text = rendering.task_text("Task T-1", "t", None, TRIAGE_NOTES, None, categories=categories)

    assert ("Looks like the parser." in text) is given
    assert text.endswith(not_shown)


def test_a_filter_may_name_plain() -> None:
    text = rendering.task_text("Task T-1", "t", None, NOTES, None, categories=["plain", "spec"])

    assert "\nPlain" in text and "\nS" in text
    assert text.endswith("Not shown: 2 reports, 1 superseded")


FILTERED = """
version: 1
projects: [mine]
steps:
  - id: work
    type: agent
    notes: NOTES
    changes_files: false
    prompt: |
      Do the work.
      {{ task }}
  - id: all
    type: agent
    changes_files: false
    prompt: |
      Then this.
      {{ issue }}
"""


@pytest.mark.parametrize(
    ("setting", "given", "not_shown"),
    [
        ("[brief, plain]", ["a brief", "a plain one", "yours"], "Not shown: 1 spec"),
        ("[]", ["yours"], "Not shown: 1 spec, 1 brief, 1 plain Note"),
        ("[triage]", ["yours"], "Not shown: 1 spec, 1 brief, 1 plain Note"),
    ],
)
def test_the_notes_setting_narrows_the_task_of_that_step_only(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    setting: str,
    given: list[str],
    not_shown: str,
) -> None:
    task = local_task(client, tmp_path)
    url = f"/api/tasks/{task['id']}/notes"
    for text, category in [("a spec", "spec"), ("a brief", "brief"), ("a plain one", None)]:
        body = {"text": text, "category": category or "plain"}
        assert client.post(url, json=body, headers={"X-Cdeck-Author": "agent"}).status_code == 201
    assert client.post(url, json={"text": "yours", "category": "report"}).status_code == 201
    write_workflow(workflows, "flow", FILTERED.replace("NOTES", setting))
    succeeds(claude, output={})

    run = finished(client, dispatched(client, task["id"], "flow")["id"])
    assert run["state"] == "completed", run

    first, second = [call["stdin"] for call in stand_in_claude.calls(claude)]
    texts = ["a spec", "a brief", "a plain one", "yours"]
    assert [t for t in texts if f":\n{t}" in first] == given
    assert not_shown in first
    assert [t for t in texts if f":\n{t}" in second] == texts
    assert "Not shown" not in second


@pytest.mark.parametrize("setting", ["[memo]", "brief", "[brief, brief]"])
def test_a_notes_setting_that_is_no_list_of_categories_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, setting: str
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "flow", FILTERED.replace("NOTES", setting))

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert "notes" in entry["unusable_reason"]


def test_the_schema_lists_the_categories_of_note_category() -> None:
    defs = files.schema()["$defs"]
    filtered = defs["agent"]["properties"]["notes"]["items"]["enum"]
    written = defs["task"]["properties"]["category"]["enum"]

    assert filtered == [*note_category.CATEGORIES, note_category.PLAIN]
    assert written == [
        c for c in note_category.CATEGORIES if c not in note_category.CDECK_CATEGORIES
    ]
    assert defs["model"]["properties"]["notes"] == {"$ref": "#/$defs/agent/properties/notes"}


GIVEN = ["spec", "brief", "decision", "research", "triage", "plain"]


@pytest.mark.parametrize(
    ("name", "filtered", "written"),
    [
        (
            "breakdown",
            ["plain", "review", "page-check", "fix", "tidy", "describe"],
            {"post-spec": ("spec", True), "stuck-note": ("report", None)},
        ),
        (
            "small",
            ["implement", "review", "page-check", "fix", "tidy", "describe"],
            {"post-brief": ("brief", True), "stuck-note": ("report", None)},
        ),
        (
            "trivial",
            ["implement", "review", "page-check", "fix", "tidy", "describe"],
            {"stuck-note": ("report", None)},
        ),
        ("implement", ["build"], {}),
        ("triage", [], {"ask": (None, None)}),
        ("triage-local", [], {"ask": (None, None)}),
    ],
)
def test_what_the_shipped_files_set(name: str, filtered: list[str], written: dict) -> None:
    text = (starting_points.TEMPLATES / f"{name}.yaml").read_text()
    steps = list(files.walk(yaml.safe_load(text)["steps"]))

    assert {s["id"]: s["notes"] for s in steps if "notes" in s} == dict.fromkeys(filtered, GIVEN)
    assert {
        s["id"]: (s.get("category"), s.get("supersedes"))
        for s in steps
        if s["type"] == "task" and "note" in s
    } == written
