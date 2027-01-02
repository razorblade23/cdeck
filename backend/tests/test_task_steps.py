"""Task steps: Labels and a Note recorded on the Run's Task as cdeck's own, nothing on GitHub."""

from pathlib import Path

import pytest
import stand_in_claude
from cdeck_cli_runner import CdeckCli
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from intake_helpers import take_on_all
from run_helpers import dispatched, finished
from sqlmodel import Session, select
from test_agent_step_runs import linked_task, succeeds
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

from cdeck.board.notes import NOTE_MAX_LENGTH
from cdeck.workflows.models import Run, Step

HEAD = "version: 1\nprojects: [mine]\nsteps:\n"
RECORD = HEAD + (
    "  - id: record\n    type: task\n    add: [triaged, ready-for-agent]\n"
    "    remove: [needs-triage]\n    note: 'Looked at {{ task.title }}.'\n"
)
AGENT = {"X-Cdeck-Author": "agent"}


def local_task(client: TestClient, tmp_path: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    return make_task(client, project["id"], "Fix the thing")


def labels_of(client: TestClient, task_id: int) -> list[dict]:
    return client.get(f"/api/tasks/{task_id}").json()["labels"]


def notes_of(client: TestClient, task_id: int) -> list[dict]:
    return client.get(f"/api/tasks/{task_id}/notes").json()


def test_a_task_step_labels_and_notes_a_local_task_as_cdeck(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    client.post(f"/api/tasks/{task['id']}/labels", json={"name": "needs-triage"})
    write_workflow(workflows, "record", RECORD)

    run = finished(client, dispatched(client, task["id"], "record")["id"])

    assert run["state"] == "completed"
    assert [(s["key"], s["state"]) for s in run["steps"]] == [("record", "succeeded")]
    labels = {x["name"]: x for x in labels_of(client, task["id"])}
    assert set(labels) == {"triaged", "ready-for-agent"}  # the triage label replaced the other
    assert {x["origin"] for x in labels.values()} == {"cdeck"}
    assert {x["run_id"] for x in labels.values()} == {run["id"]}
    [note] = notes_of(client, task["id"])
    assert (note["author"], note["text"], note["run_id"]) == (
        "cdeck",
        "Looked at Fix the thing.",
        run["id"],
    )


def test_a_task_step_works_on_a_linked_task_and_writes_nothing_to_github(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    task = linked_task(client, github, tmp_path)
    write_workflow(workflows, "record", RECORD.replace("[mine]", "[alpha]"))
    approved = client.get(f"/api/tasks/{task['id']}/workflows/record/sheet").json()["approved"]
    writes = len(github.writes)

    run = finished(client, dispatched(client, task["id"], "record", approved)["id"])

    assert run["state"] == "completed"
    assert len(github.writes) == writes
    assert [n["author"] for n in notes_of(client, task["id"])] == ["cdeck"]
    assert {x["name"] for x in labels_of(client, task["id"])} == {"triaged", "ready-for-agent"}


def test_a_step_carried_out_again_adds_no_second_note_and_keeps_a_labels_author(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    client.post(f"/api/tasks/{task['id']}/labels", json={"name": "triaged"}, headers=AGENT)
    write_workflow(workflows, "record", RECORD)
    run = finished(client, dispatched(client, task["id"], "record")["id"])
    # A restart caught the step after it wrote: it is Running again.
    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == run["id"])).one()
        step.state, step.finished_at = "running", None
        db.get(Run, run["id"]).state = "running"
        db.commit()

    again = finished(client, run["id"])

    assert again["state"] == "completed"
    assert len(notes_of(client, task["id"])) == 1
    origins = {x["name"]: x["origin"] for x in labels_of(client, task["id"])}
    assert origins == {"triaged": "agent", "ready-for-agent": "cdeck"}


SPEC = HEAD + (
    "  - id: record\n    type: task\n    note: 'The new spec.'\n"
    "    category: spec\n    supersedes: true\n"
)


def add_note(client: TestClient, task_id: int, text: str, category: str, author: str) -> int:
    response = client.post(
        f"/api/tasks/{task_id}/notes",
        json={"text": text, "category": category},
        headers=AGENT if author == "agent" else {},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def by_text(client: TestClient, task_id: int) -> dict[str, dict]:
    return {n["text"]: n for n in notes_of(client, task_id)}


def marked(note: dict) -> tuple[int, str] | None:
    mark = note["superseded"]
    return None if mark is None else (mark["note_id"], mark["marked_by"])


def run_again(client: TestClient, run_id: int) -> dict:
    """As after a restart that caught the step once it had written: it is Running again."""
    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == run_id)).one()
        step.state, step.finished_at = "running", None
        db.get(Run, run_id).state = "running"
        db.commit()
    return finished(client, run_id)


def test_a_superseding_note_marks_the_earlier_ones_of_its_category_that_are_not_yours(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    add_note(client, task["id"], "agent spec", "spec", "agent")
    add_note(client, task["id"], "your spec", "spec", "user")
    add_note(client, task["id"], "agent brief", "brief", "agent")
    write_workflow(workflows, "spec", SPEC)
    first = finished(client, dispatched(client, task["id"], "spec")["id"])
    assert first["state"] == "completed"
    second = finished(client, dispatched(client, task["id"], "spec")["id"])
    assert second["state"] == "completed"

    notes = notes_of(client, task["id"])
    *_, older, newer = notes
    assert [older["run_id"], newer["run_id"]] == [first["id"], second["id"]]
    assert (newer["author"], newer["category"], marked(newer)) == ("cdeck", "spec", None)
    # cdeck's earlier one goes with the next; the Agent's went with the first and keeps that mark.
    assert marked(older) == (newer["id"], "cdeck")
    assert marked(by_text(client, task["id"])["agent spec"]) == (older["id"], "cdeck")
    assert marked(by_text(client, task["id"])["your spec"]) is None
    assert marked(by_text(client, task["id"])["agent brief"]) is None


def test_a_superseding_step_carried_out_again_neither_adds_nor_marks_twice(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    add_note(client, task["id"], "agent spec", "spec", "agent")
    write_workflow(workflows, "spec", SPEC)
    run = finished(client, dispatched(client, task["id"], "spec")["id"])
    # A spec written since: carrying the step out again marks nothing, this one included.
    add_note(client, task["id"], "a later spec", "spec", "agent")
    before = notes_of(client, task["id"])

    assert run_again(client, run["id"])["state"] == "completed"

    assert notes_of(client, task["id"]) == before


@pytest.mark.parametrize("supersedes", [True, False])
def test_a_task_step_gives_the_category_triage(
    client: TestClient, tmp_path: Path, workflows: Path, supersedes: bool
) -> None:
    task = local_task(client, tmp_path)
    add_note(client, task["id"], "an earlier look", "triage", "agent")
    setting = "    supersedes: true\n" if supersedes else ""
    step = "  - id: record\n    type: task\n    note: 'A new look.'\n    category: triage\n"
    write_workflow(workflows, "flow", HEAD + step + setting)

    assert finished(client, dispatched(client, task["id"], "flow")["id"])["state"] == "completed"

    notes = by_text(client, task["id"])
    new = notes["A new look."]
    assert (new["author"], new["category"]) == ("cdeck", "triage")
    assert marked(notes["an earlier look"]) == ((new["id"], "cdeck") if supersedes else None)


def test_a_note_without_supersedes_marks_nothing_and_without_category_is_plain(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    add_note(client, task["id"], "agent report", "report", "agent")
    write_workflow(
        workflows,
        "flow",
        HEAD + "  - id: record\n    type: task\n    note: 'A report.'\n    category: report\n"
        "    supersedes: false\n  - id: plain\n    type: task\n    note: 'Plain.'\n",
    )

    assert finished(client, dispatched(client, task["id"], "flow")["id"])["state"] == "completed"

    notes = by_text(client, task["id"])
    assert (notes["A report."]["category"], notes["Plain."]["category"]) == ("report", None)
    assert marked(notes["agent report"]) is None


@pytest.mark.parametrize(
    ("fields", "complaint"),
    [
        ("", "One of 'add', 'remove', 'note', 'create' is required"),
        ("add: []", "add"),
        ("note: ''", "note"),
        ("add: ['{{ task.title }}']", "literal"),
        ("add: [x]\n    extra: 1", "extra"),
        ("note: x\n    category: memo", "'memo' is not one of"),
        ("note: x\n    category: continuation", "'continuation' is not one of"),
        ("note: x\n    category: carry-over", "'carry-over' is not one of"),
        ("note: x\n    category: plain", "'plain' is not one of"),
        ("note: x\n    supersedes: true", "'category' is a required property"),
        ("add: [x]\n    category: spec", "'note' is a dependency of 'category'"),
    ],
)
def test_a_task_step_with_wrong_fields_is_refused_with_the_reason(
    client: TestClient, tmp_path: Path, workflows: Path, fields: str, complaint: str
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "flow", HEAD + f"  - id: record\n    type: task\n    {fields}\n")

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_a_note_may_name_only_values_that_exist(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(
        workflows, "flow", HEAD + "  - id: record\n    type: task\n    note: '{{ nope.x }}'\n"
    )

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert "nope.x" in entry["unusable_reason"]


def test_a_task_step_shows_in_the_outline(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "record", RECORD)

    run = dispatched(client, task["id"], "record")

    [step] = run["outline"]
    assert (step["type"], step["detail"]) == (
        "task",
        "+triaged +ready-for-agent -needs-triage note",
    )


def test_cdecks_note_is_named_as_cdecks_in_show_export_and_a_later_runs_task_text(
    client: TestClient,
    cdeck_cli: CdeckCli,
    project: dict,
    workflows: Path,
    tmp_path: Path,
    claude: Path,
) -> None:
    cwd = project["working_dir"]
    task_id = int(cdeck_cli("create", "Fix it", cwd=cwd).out.strip().removeprefix("T-"))
    take_on_all(client)
    write_workflow(workflows, "record", RECORD.replace("[mine]", f"[{project['name']}]"))
    finished(client, dispatched(client, task_id, "record")["id"])

    shown = cdeck_cli("show", f"T-{task_id}", cwd=cwd).out
    out = tmp_path / "out"
    cdeck_cli("export", f"T-{task_id}", "--to", str(out), cwd=cwd)
    exported = next(out.iterdir()).read_text(encoding="utf-8")
    triage = (
        "version: 1\nprojects: [{p}]\nsteps:\n  - id: look\n    type: agent\n"
        "    changes_files: false\n    prompt: '{{{{ task }}}}'\n"
        "    output: {{type: object, required: [summary]}}\n"
    ).format(p=project["name"])
    write_workflow(workflows, "look", triage)
    succeeds(claude)
    finished(client, dispatched(client, task_id, "look")["id"])
    [call] = stand_in_claude.calls(claude)

    assert "cdeck, " in shown and "Looked at Fix it." in shown
    assert ", cdeck, " in exported
    assert "Note 1 by cdeck:\nLooked at Fix it." in call["stdin"]


def long_note_workflow(length: int) -> str:
    return HEAD + (
        f"  - id: record\n    type: task\n    add: [triaged]\n    note: '{'x' * length}'\n"
    )


def test_a_task_step_whose_note_is_exactly_the_limit_stores_the_whole_text(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "long", long_note_workflow(NOTE_MAX_LENGTH))

    run = finished(client, dispatched(client, task["id"], "long")["id"])

    assert run["state"] == "completed"
    assert [n["text"] for n in notes_of(client, task["id"])] == ["x" * NOTE_MAX_LENGTH]


def test_a_task_step_whose_note_is_over_the_limit_fails_and_writes_nothing(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "long", long_note_workflow(NOTE_MAX_LENGTH + 1))

    run = finished(client, dispatched(client, task["id"], "long")["id"])

    [step] = run["steps"]
    assert (run["state"], step["state"], step["failure_reason"]) == (
        "failed",
        "failed",
        "note_too_long",
    )
    assert notes_of(client, task["id"]) == []
    assert labels_of(client, task["id"]) == []
