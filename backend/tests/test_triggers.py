"""Label Triggers (ADR-0036): your adding a Label in cdeck begins a Run, and nothing else does."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import link, moved
from httpx2 import Response
from intake_helpers import sync_and_take_on
from run_helpers import dispatch, dispatched, finished
from sqlmodel import Session, select
from task_ids import forget_the_task_sequence
from task_numbers import rotate_numbers
from test_projects import make_project
from test_sync import REPO
from test_tasks import board
from workflow_helpers import listed, write_workflow

from cdeck.board.models import Note, Task
from cdeck.workflows.models import Run, TriggerFiring, TriggerNote

GATE = """\
version: 1
name: {name}
projects: [mine]
trigger: {{label: {label}{enabled}}}
steps:
  - id: ask
    type: gate
    message: Go?
    answers: [go, no]
"""


def triggered(
    workflows: Path, file_id: str, label: str = "needs-triage", enabled: bool | None = None
) -> None:
    switch = "" if enabled is None else f", enabled: {str(enabled).lower()}"
    write_workflow(workflows, file_id, GATE, name=file_id, label=label, enabled=switch)


def synced_project(client: TestClient, github: FakeGitHub, tmp_path: Path, *issues: int) -> dict:
    """A Project that has had its first Sync with these open Issues, which have no labels."""
    for number in issues:
        github.open_issue(REPO, number, f"issue {number}")
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    sync_and_take_on(client, project["id"])
    return project


AGENT = {"X-Cdeck-Author": "agent"}


def add(client: TestClient, task_id: int, name: str, **kwargs) -> Response:
    return client.post(f"/api/tasks/{task_id}/labels", json={"name": name}, **kwargs)


def label(github: FakeGitHub, number: int, *names: str) -> None:
    """Add labels the way you do on GitHub, outside cdeck."""
    now = github.labels_of(REPO, number)
    github.edit_issue(REPO, number, labels=(*now, *names))


def runs_of(client: TestClient, project: dict) -> list[dict]:
    """Every Run on the Project's Tasks, Child Tasks too, oldest first."""
    with Session(client.app.state.engine) as session:
        ids = session.exec(select(Task.id).where(Task.project_id == project["id"])).all()
    runs = [r for task_id in ids for r in client.get(f"/api/tasks/{task_id}/runs").json()]
    return sorted(runs, key=lambda r: r["id"])


def begun(client: TestClient, project: dict) -> list[str]:
    """The Workflow of every Run on the Project's Tasks, oldest first."""
    return [r["workflow_id"] for r in runs_of(client, project)]


def task_of(client: TestClient, project: dict, number: int) -> dict:
    state = board(client, project["id"])
    [task] = [
        t
        for column in ("now", "next", "later", "done")
        for t in state[column]
        if t["issue_number"] == number
    ]
    return task


def local_task(client: TestClient, project: dict, title: str = "mine", **extra) -> dict:
    return client.post(
        f"/api/projects/{project['id']}/tasks", json={"title": title, **extra}
    ).json()


def held(client: TestClient, run_id: int) -> Run:
    with Session(client.app.state.engine) as db:
        run = db.get(Run, run_id)
        assert run is not None
        return run


def notes_of(client: TestClient, task_id: int) -> list[dict]:
    response = client.get(f"/api/tasks/{task_id}/trigger-notes")
    assert response.status_code == 200, response.text
    return response.json()


# --- the file ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "complaint"),
    [
        ("trigger: {}", "label"),
        ("trigger: {label: ''}", "label"),
        ("trigger: {label: x, labels: [y]}", "labels"),
        ("trigger: {label: x, enabled: sometimes}", "enabled"),
        ("trigger: [x]", "trigger"),
        ("triggers: [{label: x}]", "triggers"),
    ],
)
def test_a_trigger_that_does_not_name_one_label_makes_the_file_unusable(
    client: TestClient, tmp_path: Path, workflows: Path, line: str, complaint: str
) -> None:
    project = make_project(client, tmp_path, "mine")
    (workflows / "bad.yaml").write_text(
        f"version: 1\nprojects: [mine]\n{line}\n"
        "steps:\n  - {id: ask, type: gate, message: Go, answers: [go]}\n"
    )
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "t"}).json()

    [entry] = listed(client, task["id"])

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_a_file_with_a_trigger_is_usable_and_lists_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "a", "needs-triage")
    triggered(workflows, "b", "other", enabled=False)
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "t"}).json()

    by_id = {w["id"]: w for w in listed(client, task["id"])}

    assert by_id["a"]["usable"] is True
    assert (by_id["a"]["trigger_label"], by_id["a"]["trigger_state"]) == ("needs-triage", "live")
    assert (by_id["b"]["trigger_label"], by_id["b"]["trigger_state"]) == ("other", "disabled")


def test_two_enabled_workflows_naming_one_label_are_reported_clashing_and_can_be_dispatched(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "a", "Needs-Triage")
    triggered(workflows, "b", "needs-triage")
    triggered(workflows, "c", "needs-triage", enabled=False)  # off: no part in a clash
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "t"}).json()

    by_id = {w["id"]: w for w in listed(client, task["id"])}

    assert by_id["a"]["trigger_state"] == "clashing"
    assert by_id["b"]["trigger_state"] == "clashing"
    assert by_id["c"]["trigger_state"] == "disabled"
    response = dispatch(client, task["id"], "a")
    assert response.status_code == 201, response.text


def test_clashing_workflows_neither_fire(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "a")
    triggered(workflows, "b", "NEEDS-triage")
    task = task_of(client, project, 1)

    assert add(client, task["id"], "needs-triage").status_code == 200

    assert runs_of(client, project) == []
    assert client.get(f"/api/tasks/{task['id']}/label-triggers").json() == []


# --- your adding fires -------------------------------------------------------------------------


def test_a_label_you_add_begins_a_run_at_once_holding_the_text_as_it_was(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    github.edit_issue(REPO, 1, body="It breaks.")
    sync_and_take_on(client, project["id"])
    github.comment(
        REPO, 1, "Seen on 2.0", author="ann", created_at=datetime(2020, 1, 1, tzinfo=UTC)
    )
    github.comment(
        REPO, 1, "spam", author="eve", hidden=True, created_at=datetime(2020, 1, 2, tzinfo=UTC)
    )
    task = task_of(client, project, 1)

    response = add(client, task["id"], "Needs-Triage")  # no Sync in between

    assert response.status_code == 200
    [run] = runs_of(client, project)
    assert (run["workflow_id"], run["state"]) == ("triage", "at_gate")
    assert run["trigger_label"] == "Needs-Triage"
    assert run["issue_number"] == 1
    stored = held(client, run["id"])
    assert (stored.issue_title, stored.issue_body) == ("issue 1", "It breaks.")
    assert stored.issue_comments == [{"author": "ann", "text": "Seen on 2.0"}]
    assert client.get(f"/api/runs/{run['id']}/text-change").json() == {"changed": False}


def test_a_label_you_add_to_a_local_task_begins_a_run_holding_its_title_and_body(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    task = local_task(client, project, "Fix it", body="Soon.")

    add(client, task["id"], "needs-triage")

    [run] = runs_of(client, project)
    stored = held(client, run["id"])
    assert (stored.task_title, stored.task_body, stored.issue_number) == ("Fix it", "Soon.", None)
    assert stored.trigger_label == "needs-triage"


def test_a_triggered_run_ends_a_tasks_waiting_for_your_dispatch(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    with Session(client.app.state.engine) as db:  # a local Backend's Track is waiting for you
        task = db.exec(select(Task)).one()
        task.track_awaits_dispatch = True
        db.add(task)
        db.commit()
        task_id = task.id

    add(client, task_id, "needs-triage")

    assert len(runs_of(client, project)) == 1
    assert task_of(client, project, 1)["track_awaits_dispatch"] is False


def test_a_dispatched_run_records_no_trigger(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)

    response = client.post(
        f"/api/tasks/{task['id']}/runs",
        json={
            "workflow_id": "triage",
            "approved": {"title": "issue 1", "body": "", "comments": []},
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["trigger_label"] is None


@pytest.mark.parametrize("enabled", [True, False])
def test_a_label_no_live_trigger_names_fires_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, enabled: bool
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage", enabled=enabled)
    task = local_task(client, project)

    add(client, task["id"], "bug" if enabled else "needs-triage")

    assert runs_of(client, project) == []


def test_an_invalid_file_has_no_live_trigger(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    (workflows / "bad.yaml").write_text(
        "version: 1\nprojects: [mine]\ntrigger: {label: needs-triage}\nsteps: []\n"
    )
    task = local_task(client, project)

    add(client, task["id"], "needs-triage")

    assert runs_of(client, project) == []


def test_the_labels_a_task_would_begin_a_workflow_with_are_listed(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    triggered(workflows, "off", "other", enabled=False)
    task = local_task(client, project)

    found = client.get(f"/api/tasks/{task['id']}/label-triggers").json()

    assert found == [{"label": "needs-triage", "workflow_name": "triage"}]


# --- nobody else's fires -----------------------------------------------------------------------


def test_a_label_an_agent_adds_never_fires(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    task = local_task(client, project)

    response = add(client, task["id"], "needs-triage", headers=AGENT)

    assert response.status_code == 200
    assert runs_of(client, project) == []
    with Session(client.app.state.engine) as db:
        assert list(db.exec(select(TriggerFiring))) == []


def test_a_label_on_github_never_fires_whether_added_to_a_known_or_a_new_issue(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    label(github, 1, "needs-triage")
    github.open_issue(REPO, 2, "new", labels=("needs-triage",))

    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, project["id"])

    assert runs_of(client, project) == []


def test_the_copy_of_an_issues_labels_never_fires(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    github.open_issue(REPO, 1, "issue 1", labels=("needs-triage",))
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    triggered(workflows, "triage")
    github.open_issue(REPO, 2, "issue 2", labels=("needs-triage",))
    local = local_task(client, project)

    sync_and_take_on(
        client, project["id"]
    )  # the Task for #2 comes onto the board with the label copied
    assert link(client, local["id"], 1).status_code == 200  # as does a hand Link

    assert runs_of(client, project) == []
    assert "needs-triage" in [x["name"] for x in task_of(client, project, 2)["labels"]]


def test_an_issue_closing_never_fires(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage", "wontfix")
    github.close_issue(REPO, 1, "not_planned")

    sync_and_take_on(client, project["id"])

    assert "wontfix" in [x["name"] for x in task_of(client, project, 1)["labels"]]
    assert runs_of(client, project) == []


def test_setting_an_assessment_never_fires(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage", "ready-for-human")
    task = local_task(client, project)

    body = {"kind": "human", "effort": "small"}
    response = client.put(f"/api/tasks/{task['id']}/assessment", json=body)

    assert response.status_code == 200, response.text
    assert "ready-for-human" in [x["name"] for x in response.json()["labels"]]
    assert runs_of(client, project) == []


def test_a_task_step_labelling_never_fires(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage", "triaged")
    write_workflow(
        workflows,
        "record",
        "version: 1\nprojects: [mine]\nsteps:\n  - {id: record, type: task, add: [triaged]}\n",
    )
    task = local_task(client, project)

    run = finished(client, dispatched(client, task["id"], "record")["id"])

    assert run["state"] == "completed"
    assert "triaged" in [x["name"] for x in client.get(f"/api/tasks/{task['id']}").json()["labels"]]
    assert [r["workflow_id"] for r in runs_of(client, project)] == ["record"]


# --- a Label the Task has --------------------------------------------------------------------


def test_adding_a_label_you_already_set_does_not_fire_but_removing_and_adding_it_does(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = local_task(client, project)
    add(client, task["id"], "needs-triage")  # before the Trigger exists: nothing begins
    triggered(workflows, "triage")

    add(client, task["id"], "NEEDS-TRIAGE")
    assert runs_of(client, project) == []

    client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "needs-triage"})
    add(client, task["id"], "needs-triage")

    assert begun(client, project) == ["triage"]


@pytest.mark.parametrize("by", ["agent", "cdeck", "copied"])
def test_making_a_label_someone_elses_set_yours_fires_and_makes_it_yours(
    client: TestClient, tmp_path: Path, workflows: Path, by: str
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = local_task(client, project)
    triggered(workflows, "triage")
    with Session(client.app.state.engine) as db:
        from cdeck.board.labels import put_label

        put_label(db, task["id"], "needs-triage", by)  # type: ignore[arg-type]
        db.commit()
    before = client.get(f"/api/tasks/{task['id']}").json()["labels"][0]
    assert before["origin"] == by

    mine = add(client, task["id"], "needs-triage").json()["labels"]

    assert [(x["name"], x["origin"]) for x in mine] == [("needs-triage", "user")]
    assert mine[0]["created_at"] > before["created_at"]
    assert begun(client, project) == ["triage"]
    assert add(client, task["id"], "needs-triage").status_code == 200
    assert len(runs_of(client, project)) == 1  # yours already: nothing more happens


def test_an_agent_adding_a_label_that_is_there_changes_nothing_and_never_fires(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = local_task(client, project)
    add(client, task["id"], "needs-triage")
    triggered(workflows, "triage")
    client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "needs-triage"})
    add(client, task["id"], "needs-triage", headers=AGENT)

    add(client, task["id"], "needs-triage", headers=AGENT)

    assert runs_of(client, project) == []


# --- the text ---------------------------------------------------------------------------------


def test_comments_and_notes_written_or_edited_after_the_label_are_left_out(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    old = datetime(2020, 1, 1, tzinfo=UTC)
    later = datetime.now(UTC) + timedelta(hours=1)
    github.comment(REPO, 1, "before", created_at=old)
    github.comment(REPO, 1, "after", created_at=later)
    github.comment(REPO, 1, "edited after", created_at=old, edited_at=later)
    github.comment(REPO, 1, "edited before", created_at=old, edited_at=old + timedelta(days=1))
    for text in ("note before", "note after", "note edited after"):
        assert client.post(f"/api/tasks/{task['id']}/notes", json={"text": text}).status_code < 300
    with Session(client.app.state.engine) as db:
        by_text = {n.text: n for n in db.exec(select(Note))}
        by_text["note before"].created_at = datetime(2020, 1, 1, tzinfo=UTC)
        by_text["note after"].created_at = datetime.now(UTC) + timedelta(hours=1)
        by_text["note edited after"].created_at = datetime(2020, 1, 1, tzinfo=UTC)
        by_text["note edited after"].edited_at = datetime.now(UTC) + timedelta(hours=1)
        db.add_all(by_text.values())
        db.commit()

    add(client, task["id"], "needs-triage")

    [run] = runs_of(client, project)
    stored = held(client, run["id"])
    assert [c["text"] for c in stored.issue_comments or []] == ["before", "edited before"]
    assert [n["text"] for n in stored.task_notes or []] == ["note before"]


def test_a_note_marked_after_the_label_is_held_as_current_with_its_category_as_it_is_now(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    for text in ("replacement", "marked before", "marked after", "marked anew"):
        assert client.post(f"/api/tasks/{task['id']}/notes", json={"text": text}).status_code < 300
    ids = {n["text"]: n["id"] for n in client.get(f"/api/tasks/{task['id']}/notes").json()}
    for text in ("marked before", "marked after", "marked anew"):
        body = {"superseded_by_note_id": ids["replacement"], "category": "spec"}
        assert client.patch(f"/api/notes/{ids[text]}/mark", json=body).status_code == 200
    with Session(client.app.state.engine) as db:
        db.get(Note, ids["marked after"]).superseded_at = datetime.now(UTC) + timedelta(hours=1)
        db.commit()
    # Superseded before the Label, and pointed at another Note after it.
    later = datetime.now(UTC) + timedelta(hours=1)
    monkeypatch.setattr("cdeck.board.note_marks.utcnow", lambda: later)
    body = {"superseded_by_note_id": ids["marked before"]}
    assert client.patch(f"/api/notes/{ids['marked anew']}/mark", json=body).status_code == 200

    add(client, task["id"], "needs-triage")

    [run] = runs_of(client, project)
    stored = held(client, run["id"])
    assert [(n["text"], n["category"], n["superseded_by"]) for n in stored.task_notes] == [
        ("replacement", None, None),
        ("marked before", "spec", f"Note {ids['replacement']}"),
        ("marked after", "spec", None),
        ("marked anew", "spec", f"Note {ids['marked before']}"),
    ]


def test_an_issue_edited_since_cdeck_held_its_text_does_not_begin_the_run_and_the_card_says_why(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    github.edit_issue(REPO, 1, title="Renamed on GitHub")  # cdeck still holds the old title

    add(client, task["id"], "needs-triage")

    assert runs_of(client, project) == []
    [note] = notes_of(client, task["id"])
    assert note["reason"] == "issue_changed"
    assert "edited after you added the Label" in note["message"]
    with Session(client.app.state.engine) as db:
        assert list(db.exec(select(TriggerFiring))) == []


# --- a restart --------------------------------------------------------------------------------


def test_a_restart_between_the_label_and_the_run_neither_loses_nor_doubles_the_run(
    client: TestClient, tmp_path: Path, workflows: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    task = local_task(client, project)
    runs = client.app.state.runs
    with monkeypatch.context() as dies:
        dies.setattr(runs, "begin_triggered", lambda project_id: None)  # the app dies here
        add(client, task["id"], "needs-triage")

    assert runs_of(client, project) == []
    with Session(client.app.state.engine) as db:
        assert len(list(db.exec(select(TriggerFiring)))) == 1  # saved with the Label

    runs.begin_all_triggered()  # what the next start does
    runs.begin_all_triggered()

    assert begun(client, project) == ["triage"]
    with Session(client.app.state.engine) as db:
        assert list(db.exec(select(TriggerFiring))) == []


def test_a_firing_whose_issue_cannot_be_read_stays_and_is_tried_again(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    github.during_fetch = lambda: setattr(github, "failure", "GitHub is down")

    add(client, task["id"], "needs-triage")

    assert runs_of(client, project) == []
    github.failure = None
    sync_and_take_on(client, project["id"])  # carries the firing still waiting into its Run
    assert begun(client, project) == ["triage"]


@pytest.mark.parametrize("again", [False, True])
def test_taking_the_label_off_while_the_issue_cannot_be_read_takes_the_run_back(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, again: bool
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    github.during_fetch = lambda: setattr(github, "failure", "GitHub is down")
    add(client, task["id"], "needs-triage")
    assert (
        client.delete(
            f"/api/tasks/{task['id']}/labels", params={"name": "needs-triage"}
        ).status_code
        == 200
    )
    if again:
        add(client, task["id"], "needs-triage")

    github.failure = None
    sync_and_take_on(client, project["id"])

    # Added again, only that adding counts: one Run, and no note about the first.
    assert begun(client, project) == (["triage"] if again else [])
    assert [n["reason"] for n in notes_of(client, task["id"])] == ([] if again else ["label_gone"])


# --- drops ------------------------------------------------------------------------------------


def test_a_label_on_a_task_with_an_unfinished_run_is_dropped_with_a_note_and_not_queued(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    task = local_task(client, project)
    add(client, task["id"], "needs-triage")
    [first] = runs_of(client, project)
    client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "needs-triage"})

    add(client, task["id"], "needs-triage")  # again, while the first Run is At a Gate

    assert [r["id"] for r in runs_of(client, project)] == [first["id"]]
    [note] = notes_of(client, task["id"])
    assert (note["label"], note["reason"]) == ("needs-triage", "already_has_a_run")
    client.post(f"/api/runs/{first['id']}/answer", json={"answer": "go"})  # not queued behind it
    assert [r["id"] for r in runs_of(client, project)] == [first["id"]]


def test_deleting_a_task_deletes_its_notes(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    triggered(workflows, "other", "second")
    task = local_task(client, project)
    add(client, task["id"], "needs-triage")
    add(client, task["id"], "second")
    assert notes_of(client, task["id"])

    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204

    with Session(client.app.state.engine) as db:
        assert db.exec(select(TriggerNote)).all() == []


def test_a_note_is_dismissed_and_gone(client: TestClient, tmp_path: Path, workflows: Path) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    triggered(workflows, "other", "second")
    task = local_task(client, project)
    add(client, task["id"], "needs-triage")
    add(client, task["id"], "second")  # one begins, one drops
    local_task(client, project, "other")
    number = rotate_numbers(client, project["id"])
    [note] = notes_of(client, task["id"])
    [listed_note] = client.get(f"/api/projects/{project['id']}/trigger-notes").json()
    for found in (note, listed_note):
        assert (found["task_id"], found["task_number"]) == (task["id"], number[task["id"]])

    assert client.delete(f"/api/trigger-notes/{note['id']}").status_code == 204

    assert notes_of(client, task["id"]) == []
    assert client.delete(f"/api/trigger-notes/{note['id']}").status_code == 404


def test_a_label_on_a_task_in_done_is_dropped_with_a_note(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    moved(client, task["id"], "done")

    add(client, task["id"], "needs-triage")

    assert runs_of(client, project) == []
    [note] = notes_of(client, task["id"])
    assert note["reason"] == "task_done"


def test_a_label_whose_issue_has_closed_is_dropped_with_a_note(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    github.close_issue(REPO, 1)  # not yet synced: cdeck finds out as the Run begins

    add(client, task["id"], "needs-triage")

    assert runs_of(client, project) == []
    assert [n["reason"] for n in notes_of(client, task["id"])] == ["issue_not_open"]


def test_a_projects_notes_are_listed_together_and_no_other_projects(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    (tmp_path / "other").mkdir()
    other = make_project(client, tmp_path / "other", "other")
    triggered(workflows, "triage")
    first, second = (local_task(client, project, f"t{n}") for n in (1, 2))
    for task in (first, second):
        moved(client, task["id"], "done")
        add(client, task["id"], "needs-triage")

    listed_notes = client.get(f"/api/projects/{project['id']}/trigger-notes").json()

    assert [n["task_id"] for n in listed_notes] == [first["id"], second["id"]]
    assert client.get(f"/api/projects/{other['id']}/trigger-notes").json() == []
    assert client.get("/api/projects/9999/trigger-notes").status_code == 404
    assert client.delete(f"/api/trigger-notes/{listed_notes[0]['id']}").status_code == 204
    after = client.get(f"/api/projects/{project['id']}/trigger-notes").json()
    assert [n["task_id"] for n in after] == [second["id"]]


def test_a_label_whose_workflow_cannot_be_dispatched_is_dropped_with_its_reason(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(
        workflows,
        "build",
        "version: 1\nprojects: [mine]\ntrigger: {label: build}\n"
        "steps:\n  - {id: b, type: agent, prompt: Build it.}\n",
    )  # it changes files, and Parallel Sessions are off
    task = local_task(client, project)

    add(client, task["id"], "build")

    assert runs_of(client, project) == []
    [note] = notes_of(client, task["id"])
    assert note["reason"] == "workflow_unusable"
    assert "Parallel Sessions" in note["message"]


def test_every_label_gets_its_own_run_queued_in_the_order_added(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    tasks = [local_task(client, project, f"t{n}") for n in (1, 2, 3)]

    for task in reversed(tasks):
        add(client, task["id"], "needs-triage")

    runs = runs_of(client, project)
    assert [r["task_id"] for r in runs] == [t["id"] for t in reversed(tasks)]
    assert [r["trigger_label"] for r in runs] == ["needs-triage"] * 3


# --- deleting the Task -----------------------------------------------------------------------


def waiting(
    client: TestClient, tmp_path: Path, workflows: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict, dict]:
    """A Project and a Task of it, with a Label added whose Run has not begun yet."""
    project = make_project(client, tmp_path, "mine")
    triggered(workflows, "triage")
    task = local_task(client, project)
    with monkeypatch.context() as held_back:
        held_back.setattr(client.app.state.runs, "begin_triggered", lambda project_id: None)
        add(client, task["id"], "needs-triage")
    return project, task


def nothing_of_triggers(client: TestClient) -> None:
    with Session(client.app.state.engine) as db:
        assert list(db.exec(select(TriggerFiring))) == []
        assert list(db.exec(select(TriggerNote))) == []
        assert list(db.exec(select(Run))) == []


def test_a_later_task_with_a_deleted_ones_id_gets_nothing_of_its_waiting_trigger(
    client: TestClient, tmp_path: Path, workflows: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, task = waiting(client, tmp_path, workflows, monkeypatch)
    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204
    nothing_of_triggers(client)  # gone at once
    forget_the_task_sequence(client)
    later = local_task(client, project)
    assert later["id"] == task["id"]

    client.app.state.runs.begin_triggered(project["id"])

    nothing_of_triggers(client)


@pytest.mark.parametrize(
    ("during", "enabled"),
    [
        ("check_merges", None),  # on the way to beginning a Run
        ("read_workflow", False),  # on the way to dropping the Trigger
    ],
)
def test_a_task_deleted_midway_through_the_pass_leaves_nothing_to_do(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    during: str,
    enabled: bool | None,
) -> None:
    project, task = waiting(client, tmp_path, workflows, monkeypatch)
    triggered(workflows, "triage", enabled=enabled)
    runs = client.app.state.runs
    real = getattr(runs, during)
    deletions = []

    def delete_then(*args):
        if not deletions:
            deletions.append(client.delete(f"/api/tasks/{task['id']}").status_code)
        return real(*args)

    monkeypatch.setattr(runs, during, delete_then)

    runs.begin_triggered(project["id"])

    assert deletions == [204]
    nothing_of_triggers(client)
    assert [r for r in caplog.records if r.levelname == "ERROR"] == []


def test_a_task_deleted_while_its_issue_is_read_leaves_nothing_to_do(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    runs = client.app.state.runs
    with monkeypatch.context() as held_back:
        held_back.setattr(runs, "begin_triggered", lambda project_id: None)
        add(client, task["id"], "needs-triage")
    statuses = []
    github.during_fetch = lambda: statuses.append(
        client.delete(f"/api/tasks/{task['id']}").status_code
    )

    runs.begin_triggered(project["id"])

    assert statuses == [204]
    nothing_of_triggers(client)
    assert [r for r in caplog.records if r.levelname == "ERROR"] == []
