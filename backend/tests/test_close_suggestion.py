"""A Close suggestion (ADR-0089): where Triage suggests that a Task is a duplicate, already done or
not worth doing, its Run waits at a Gate cdeck adds, to accept or refuse.
"""

from datetime import timedelta
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, retry_run
from sqlmodel import Session, select
from test_blockers import block
from test_follow_on_notes import held_notes
from test_intake import read, runs_of, waiting
from test_other_tasks import change, intake_task
from test_run_notifications import sent
from test_take_on import taken
from test_tasks import make_task
from test_track_handover import TRIAGE, described, triaging
from test_web_push import register
from track_helpers import add_kinds, assess, pick, project_of
from workflow_helpers import minimal, write_workflow
from worktree_helpers import switched_on

from cdeck.board.models import Note, utcnow
from cdeck.workflows.models import Attempt, Run, Step

FIELDS = """\
        found: {type: string}
        suggestion:
          type: string
          enum: [none, duplicate, already_done, not_worth_doing, blocked, needs_info]
        proof: {type: string}
        related: {type: array, items: {type: integer}}
"""
SUGGESTING = TRIAGE.replace(
    "      reason: why\n",
    "      reason: why\n      note: found\n"
    "      suggest: {value: suggestion, reason: proof, related: related}\n",
).replace("        why: {type: string}\n", "        why: {type: string}\n" + FIELDS)
SUGGESTING = SUGGESTING.replace("areas, why]\n", "areas, why, suggestion]\n")


def said(suggestion: str, *related: int, **output: object) -> dict:
    return {
        "outcome": "routed",
        **described("small"),
        "why": "One file.",
        "found": "In chapter 3.",
        "suggestion": suggestion,
        "proof": "It is there.",
        "related": list(related),
        **output,
    }


def says(claude: Path, *outputs: dict) -> None:
    sequence = [{"lines": [stand_in_claude.init(), stand_in_claude.result(o)]} for o in outputs]
    stand_in_claude.script(claude, sequence=sequence)


def suggesting(client: TestClient, tmp_path: Path, workflows: Path) -> tuple[dict, dict]:
    project, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "triage", SUGGESTING)
    return project, task


def triage(client: TestClient, task: dict) -> dict:
    return finished(client, dispatched(client, task["id"], "triage")["id"])


def answer(client: TestClient, run: dict, text: str, **body: object):
    return client.post(f"/api/runs/{run['id']}/answer", json={"answer": text, **body})


def answered(client: TestClient, run: dict, text: str, **body: object) -> dict:
    response = answer(client, run, text, **body)
    assert response.status_code == 200, response.text
    return response.json()


def finish(client: TestClient, task: dict, wontfix: bool = False) -> None:
    response = client.post(f"/api/tasks/{task['id']}/finish", json={"wontfix": wontfix})
    assert response.status_code == 200, response.text


def notes_of(client: TestClient, task: dict) -> list[dict]:
    return client.get(f"/api/tasks/{task['id']}/notes").json()


def by_cdeck(client: TestClient, task: dict) -> list[str]:
    return [n["text"] for n in notes_of(client, task) if n["author"] == "cdeck"]


def dropped(client: TestClient, task: dict) -> bool:
    return "wontfix" in [label["name"] for label in read(client, task["id"])["labels"]]


def assert_went_on(client: TestClient, task: dict, run: dict) -> None:
    """The Task went on as if nothing had been suggested."""
    assert run["state"] == "completed", run
    assert run["suggestion"] is None
    assert read(client, task["id"])["effort"] == "small"
    assert get_run(client, run["follow_on"]["run_id"])["workflow_id"] == "small"


def assert_waits(client: TestClient, task: dict, run: dict, value: str) -> None:
    assert run["state"] == "at_gate", run
    assert run["suggestion"]["value"] == value
    now = read(client, task["id"])
    assert (now["kind"], now["effort"], now["areas"]) == (None, None, [])
    assert now["suggestion"] == run["suggestion"]


# --- When a suggestion counts ---------------------------------------------------------------


@pytest.mark.parametrize("state", ["open", "done", "wontfix"])
def test_a_duplicate_of_a_task_that_is_not_in_intake_waits_at_a_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, state: str
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "The same")
    if state != "open":
        finish(client, other, wontfix=state == "wontfix")
    says(claude, said("duplicate", other["number"]))

    run = triage(client, task)

    assert_waits(client, task, run, "duplicate")
    suggestion = run["suggestion"]
    [related] = suggestion["related"]
    assert (related["number"], related["title"]) == (other["number"], "The same")
    assert related["column"] == ("later" if state == "open" else "done")
    assert suggestion["reason"] == "It is there."
    assert suggestion["assessment"] == {"kind": "technical", "effort": "small", "areas": []}
    assert (suggestion["track"], suggestion["answer"]) == ("small", None)
    assert run["gate"]["step_key"] == "cdeck:suggestion"
    assert run["gate"]["answers"] == ["accept", "refuse"]
    assert all(e["effect"] for e in run["gate"]["effects"])
    assert "It is there." in run["gate"]["message"]
    assert by_cdeck(client, task) == ["In chapter 3."]
    assert by_cdeck(client, other) == []
    [item] = client.get("/api/desk").json()["needs_you"]
    assert item["suggestion"] == suggestion


def test_only_tasks_in_intake_make_no_gate_and_each_gets_one_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    parked = intake_task(client, project, "Parked")
    below = intake_task(client, project, "Below")
    change(client, below, parent_id=parked["id"])
    says(claude, said("duplicate", below["number"], parked["number"]))

    run = triage(client, task)

    assert_went_on(client, task, run)
    for other in (parked, below):
        [note] = notes_of(client, other)
        assert (note["author"], note["category"], note["run_id"]) == ("cdeck", None, run["id"])
        assert f"duplicate of T-{task['number']}: Fix it" in note["text"]


def test_with_an_open_task_and_one_in_intake_only_the_open_one_counts(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    parked = intake_task(client, project, "Parked")
    other = make_task(client, project["id"], "Open")
    says(claude, said("duplicate", parked["number"], other["number"]))

    run = triage(client, task)

    assert_waits(client, task, run, "duplicate")
    assert [t["number"] for t in run["suggestion"]["related"]] == [other["number"]]
    assert notes_of(client, parked) == []


def test_the_task_itself_unknown_numbers_and_repeats_are_dropped(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Open")
    says(claude, said("duplicate", task["number"], 999, other["number"], other["number"]))

    run = triage(client, task)

    assert [t["number"] for t in run["suggestion"]["related"]] == [other["number"]]


def test_a_number_that_no_task_can_have_is_dropped(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Open")
    says(claude, said("duplicate", 10**20, -(10**20), 0, other["number"]))

    run = triage(client, task)

    assert_waits(client, task, run, "duplicate")
    assert [t["number"] for t in run["suggestion"]["related"]] == [other["number"]]


# --- A Task below this one ------------------------------------------------------------------


def test_a_task_below_this_one_is_not_what_it_duplicates(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    child = make_task(client, project["id"], "Part", parent_id=task["id"])
    below = make_task(client, project["id"], "Part of the part", parent_id=child["id"])
    parked = intake_task(client, project, "Parked part")
    change(client, parked, parent_id=child["id"])
    says(claude, said("duplicate", child["number"], below["number"], parked["number"]))

    run = triage(client, task)

    assert_went_on(client, task, run)
    assert [notes_of(client, t) for t in (child, below, parked)] == [[], [], []]


def test_only_those_not_below_this_one_are_listed_as_duplicates(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    child = make_task(client, project["id"], "Part", parent_id=task["id"])
    other = make_task(client, project["id"], "Open")
    says(claude, said("duplicate", child["number"], other["number"]))

    run = triage(client, task)

    assert [t["number"] for t in run["suggestion"]["related"]] == [other["number"]]


def test_a_duplicate_of_a_task_above_this_one_waits_at_a_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    parent = make_task(client, project["id"], "Whole")
    change(client, task, parent_id=parent["id"])
    says(claude, said("duplicate", parent["number"]))

    run = triage(client, task)

    assert_waits(client, task, run, "duplicate")
    assert [t["number"] for t in run["suggestion"]["related"]] == [parent["number"]]


def test_a_related_task_moved_below_this_one_is_left_out_on_accept(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    first, second = (make_task(client, project["id"], t) for t in ("First", "Second"))
    says(claude, said("duplicate", first["number"], second["number"]))
    run = triage(client, task)
    change(client, first, parent_id=task["id"])

    run = answered(client, run, "accept", children="wontfix")

    assert [t["number"] for t in run["suggestion"]["related"]] == [second["number"]]
    assert by_cdeck(client, first) == []
    assert len(by_cdeck(client, second)) == 1


def test_a_duplicate_of_tasks_all_moved_below_it_is_not_accepted(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Open")
    says(claude, said("duplicate", other["number"]))
    run = triage(client, task)
    change(client, other, parent_id=task["id"])

    refused = answer(client, run, "accept", children="wontfix")

    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "suggestion_related_gone"
    assert get_run(client, run["id"])["state"] == "at_gate"
    assert read(client, task["id"])["column"] != "done"
    assert read(client, other["id"])["column"] != "done"


def test_a_note_in_intake_of_a_deleted_run_with_the_same_id_does_not_count(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    parked = intake_task(client, project, "Parked")
    output = said("duplicate", parked["number"], kind="human")
    says(claude, output, output)
    first = triage(client, task)
    delete(client, task)
    second = make_task(client, project["id"], "Second")

    run = triage(client, second)

    assert run["id"] == first["id"]  # the deleted Run's id was given out again
    assert len(by_cdeck(client, parked)) == 2


def test_a_triage_note_of_a_deleted_run_with_the_same_id_does_not_count(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = suggesting(client, tmp_path, workflows)
    with Session(client.app.state.engine) as db:
        db.add(
            Note(
                task_id=task["id"],
                author="cdeck",
                text="From a deleted Run.",
                category="triage",
                run_id=1,
                step_key="triage",
                created_at=utcnow() - timedelta(days=1),
            )
        )
        db.commit()
    says(claude, said("none"))

    run = triage(client, task)

    assert run["id"] == 1
    assert "In chapter 3." in by_cdeck(client, task)


def test_a_duplicate_of_nothing_goes_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = suggesting(client, tmp_path, workflows)
    says(claude, said("duplicate", task["number"], 999))

    assert_went_on(client, task, triage(client, task))


@pytest.mark.parametrize("value", ["already_done", "not_worth_doing"])
@pytest.mark.parametrize("where", ["none", "open", "intake"])
def test_already_done_and_not_worth_doing_wait_whatever_is_related(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, value: str, where: str
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    related = []
    if where != "none":
        make = intake_task if where == "intake" else lambda c, p, t: make_task(c, p["id"], t)
        related = [make(client, project, "Other")]
    says(claude, said(value, *[t["number"] for t in related]))

    run = triage(client, task)

    assert_waits(client, task, run, value)
    assert len(run["suggestion"]["related"]) == len(related)
    assert all(by_cdeck(client, t) == [] for t in related)


@pytest.mark.parametrize("value", ["none", "needs_info"])
def test_any_other_value_suggests_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, value: str
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Other")
    says(claude, said(value, other["number"]))

    assert_went_on(client, task, triage(client, task))


def test_an_escalate_ignores_a_suggestion(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = suggesting(client, tmp_path, workflows)
    assert assess(client, task["id"], effort="small").is_success
    says(claude, said("already_done", outcome="escalate"))

    run = triage(client, task)

    assert run["state"] == "completed", run
    assert run["suggestion"] is None
    assert read(client, task["id"])["suggestion"] is None


def test_a_waiting_suggestion_holds_up_no_other_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Other")
    says(claude, said("already_done"), said("none"))

    assert triage(client, task)["state"] == "at_gate"

    assert triage(client, other)["state"] == "completed"


def test_an_agent_may_not_answer(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = suggesting(client, tmp_path, workflows)
    says(claude, said("already_done"))
    run = triage(client, task)

    for text in ("accept", "refuse"):
        response = client.post(
            f"/api/runs/{run['id']}/answer",
            json={"answer": text},
            headers={"X-Cdeck-Author": "agent"},
        )
        assert response.status_code == 403, response.text
    assert get_run(client, run["id"])["state"] == "at_gate"


def test_the_gates_notification_has_no_buttons(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    _, task = suggesting(client, tmp_path, workflows)
    register(client)
    says(claude, said("already_done"))

    triage(client, task)

    [message] = sent(push_sender)
    assert not message.get("answers")


# --- Accept ---------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["duplicate", "already_done", "not_worth_doing"])
def test_accepting_finishes_the_task_as_wontfix_and_leaves_it_untriaged(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, value: str
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    change(client, task, body="The chapter is wrong.")
    other = make_task(client, project["id"], "Open")
    done = make_task(client, project["id"], "Done before")
    finish(client, done)
    says(claude, said(value, other["number"], done["number"]))

    run = answered(client, triage(client, task), "accept")

    assert run["state"] == "completed"
    assert run["follow_on"] is None
    assert [(s["key"], s["state"]) for s in run["steps"]] == [
        ("triage", "succeeded"),
        ("cdeck:suggestion", "succeeded"),
        ("tell", "skipped"),
    ]
    assert run["suggestion"]["answer"] == "accept"
    now = read(client, task["id"])
    assert (now["column"], now["kind"], now["effort"]) == ("done", None, None)
    assert dropped(client, task)
    assert now["suggestion"]["answer"] == "accept"
    assert [t["number"] for t in now["suggestion"]["related"]] == [
        other["number"],
        done["number"],
    ]
    assert by_cdeck(client, done) == []
    if value == "duplicate":
        [text] = by_cdeck(client, other)
        assert f"T-{task['number']} was closed as a duplicate of this Task." in text
        assert "Fix it\n\nThe chapter is wrong." in text
    else:
        assert by_cdeck(client, other) == []


def test_a_task_taken_out_of_done_no_longer_says_it_was_closed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = suggesting(client, tmp_path, workflows)
    says(claude, said("already_done"))
    answered(client, triage(client, task), "accept")

    moved = client.post(f"/api/tasks/{task['id']}/move", json={"column": "later", "position": 0})
    assert moved.status_code == 200, moved.text
    finish(client, task)

    assert read(client, task["id"])["suggestion"] is None


def test_accepting_asks_about_open_child_tasks_before_anything_changes(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    child = make_task(client, project["id"], "Part", parent_id=task["id"])
    other = make_task(client, project["id"], "Open")
    says(claude, said("duplicate", other["number"]))
    run = triage(client, task)

    refused = answer(client, run, "accept")

    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "children_open"
    assert get_run(client, run["id"])["state"] == "at_gate"
    assert read(client, task["id"])["column"] != "done"
    assert by_cdeck(client, other) == []

    assert answered(client, run, "accept", children="wontfix")["state"] == "completed"
    assert read(client, child["id"])["column"] == "done"
    assert dropped(client, child)


def test_accepting_asks_about_the_runs_that_wait_for_the_task(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    later = make_task(client, project["id"], "Later")
    assert block(client, later["id"], task["id"]).is_success
    minimal(workflows, "work", "mine")
    queued = dispatched(client, later["id"], "work")
    says(claude, said("already_done"))
    run = triage(client, task)

    refused = answer(client, run, "accept")

    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "queued_runs"
    assert get_run(client, run["id"])["state"] == "at_gate"
    assert get_run(client, queued["id"])["state"] == "queued"
    assert read(client, task["id"])["column"] != "done"

    assert answered(client, run, "accept", runs_answered=[queued["id"]])["state"] == "completed"
    assert get_run(client, queued["id"])["state"] == "cancelled"


def delete(client: TestClient, task: dict) -> None:
    response = client.delete(f"/api/tasks/{task['id']}")
    assert response.status_code == 204, response.text


def test_accepting_leaves_out_a_related_task_that_is_gone(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    first, second = (make_task(client, project["id"], t) for t in ("First", "Second"))
    says(claude, said("duplicate", first["number"], second["number"]))
    run = triage(client, task)
    delete(client, first)

    run = answered(client, run, "accept")

    assert [t["number"] for t in run["suggestion"]["related"]] == [second["number"]]
    assert len(by_cdeck(client, second)) == 1


def test_a_duplicate_of_tasks_that_are_all_gone_is_not_accepted(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Open")
    says(claude, said("duplicate", other["number"]))
    run = triage(client, task)
    delete(client, other)

    refused = answer(client, run, "accept")

    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "suggestion_related_gone"
    assert get_run(client, run["id"])["state"] == "at_gate"
    assert read(client, task["id"])["column"] != "done"


# --- Refuse ---------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["duplicate", "already_done", "not_worth_doing"])
def test_refusing_saves_the_assessment_and_the_task_goes_on_with_your_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, value: str
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    other = make_task(client, project["id"], "Open")
    says(claude, said(value, other["number"]))

    run = answered(client, triage(client, task), "refuse", note="Still wanted.")

    assert run["state"] == "completed"
    assert run["suggestion"]["answer"] == "refuse"
    assert (run["track_to"], run["track_to_reason"]) == ("small", "One file.")
    now = read(client, task["id"])
    assert (now["kind"], now["effort"], now["assessment_source"]) == (
        "technical",
        "small",
        "triage",
    )
    assert now["suggestion"] is None
    assert not dropped(client, task)
    follow = get_run(client, run["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["approval"]) == ("small", None)
    [carried] = [text for _, text in held_notes(client, follow["id"]) if "Still wanted." in text]
    assert "Note at Gate cdeck:suggestion (refuse): Still wanted." in carried
    assert by_cdeck(client, task).count("In chapter 3.") == 1
    assert by_cdeck(client, other) == []


def test_refusing_routes_by_the_rules_as_they_are_then(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    # A Project unlike cdeck: a book, with a Kind and an Area of its own and no Kind for bugs.
    project, task = suggesting(client, tmp_path, workflows)
    add_kinds(client, project["id"], translate="Into another language.")
    glossary = {"areas": [{"name": "glossary", "description": "The terms of the book."}]}
    assert client.patch(f"/api/projects/{project['id']}", json=glossary).status_code == 200
    says(claude, said("already_done", kind="translate", areas=["glossary"]))
    run = triage(client, task)
    assert run["suggestion"]["track"] == "small"
    minimal(workflows, "into", "mine")
    assert pick(client, project["id"], translate="into").is_success
    assert get_run(client, run["id"])["suggestion"]["track"] == "translate"

    run = answered(client, run, "refuse")

    assert read(client, task["id"])["track"] == "translate"
    assert get_run(client, run["follow_on"]["run_id"])["workflow_id"] == "into"


@pytest.mark.parametrize("gone", ["Kind", "Area"])
def test_a_kind_or_area_removed_meanwhile_leaves_the_gate_waiting(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, gone: str
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    add_kinds(client, project["id"], translate="Into another language.")
    says(claude, said("already_done", kind="translate", areas=["ui"]))
    run = triage(client, task)
    if gone == "Kind":
        kinds = project_of(client, project["id"])["kinds"]
        left = {"kinds": [k for k in kinds if k["name"] != "translate"]}
    else:
        left = {"areas": []}
    assert client.patch(f"/api/projects/{project['id']}", json=left).status_code == 200

    refused = answer(client, run, "refuse")

    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "assessment_value_removed"
    named = "the Kind translate" if gone == "Kind" else "the Area ui"
    assert named in refused.json()["message"]
    assert get_run(client, run["id"])["state"] == "at_gate"
    assert read(client, task["id"])["kind"] is None


@pytest.mark.parametrize("on", [False, True])
def test_refusing_keeps_the_approval_of_the_take_on(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path, on: bool
) -> None:
    project = switched_on(client, git, tmp_path)
    write_workflow(workflows, "triage", SUGGESTING.replace("[mine]", f"[{project['name']}]"))
    minimal(workflows, "small", project["name"])
    assert pick(client, project["id"], triage="triage", small="small").is_success
    tracks = project_of(client, project["id"])["tracks"]
    switched = [t | {"start_when_taken_on": on} if t["name"] == "small" else t for t in tracks]
    assert client.patch(f"/api/projects/{project['id']}", json={"tracks": switched}).is_success
    task = waiting(client, project)
    says(claude, said("already_done"))
    run = finished(client, taken(client, task["id"])["run"]["id"])
    assert run["state"] == "at_gate", run

    run = answered(client, run, "refuse")

    if on:
        follow = get_run(client, run["follow_on"]["run_id"])
        assert (follow["workflow_id"], follow["approval"]) == ("small", None)
        assert read(client, task["id"])["track_awaits_dispatch"] is False
    else:
        assert run["follow_on"] is None
        assert "Start when taken on is off" in run["track_note"]
        assert read(client, task["id"])["track_awaits_dispatch"] is True
        assert len(runs_of(client, task["id"])) == 1


# --- Restart, Retry -------------------------------------------------------------------------


def test_a_step_settled_again_after_a_restart_writes_no_second_note(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = suggesting(client, tmp_path, workflows)
    parked = intake_task(client, project, "Parked")
    says(claude, said("duplicate", parked["number"], kind="human"))
    run = triage(client, task)
    assert run["state"] == "completed", run
    # A restart caught the Run after it wrote: the Attempt is settled again from its record.
    assert client.delete(f"/api/tasks/{task['id']}/assessment").is_success
    with Session(client.app.state.engine) as db:
        steps = list(db.exec(select(Step).where(Step.run_id == run["id"])))
        for step in steps:
            if step.key != "triage":
                db.delete(step)
        [step] = [s for s in steps if s.key == "triage"]
        attempt = db.exec(select(Attempt).where(Attempt.step_id == step.id)).one()
        step.state, step.finished_at = "running", None
        attempt.state, attempt.finished_at = "running", None
        db.get_one(Run, run["id"]).state = "running"
        db.commit()

    assert finished(client, run["id"])["state"] == "completed"

    assert len(by_cdeck(client, parked)) == 1
    assert by_cdeck(client, task).count("In chapter 3.") == 1


def test_a_run_cancelled_at_the_gate_is_not_retried(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = suggesting(client, tmp_path, workflows)
    says(claude, said("already_done"))
    run = triage(client, task)
    assert client.post(f"/api/runs/{run['id']}/cancel").is_success

    refused = retry_run(client, run["id"])

    assert refused.status_code == 409, refused.text
    assert refused.json()["reason"] == "run_not_retryable"
    now = read(client, task["id"])
    assert (now["kind"], now["suggestion"]) == (None, None)
    assert by_cdeck(client, task) == ["In chapter 3."]
