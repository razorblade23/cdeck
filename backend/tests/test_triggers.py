"""Label Triggers in Sync (ADR-0018): which label gains begin a Run, and which never do."""

from pathlib import Path
from threading import Thread

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import link, moved
from run_helpers import approved_text, dispatched, finished, get_run
from sqlmodel import Session, select
from test_projects import make_project
from test_sync import REPO, sync
from test_sync_timer import wait_until
from test_tasks import board
from workflow_helpers import listed, write_workflow

from cdeck.board.models import Project, Task
from cdeck.workflows.models import OwnLabel, TriggerFiring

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

LABELLING = """\
version: 1
projects: [mine]
steps:
  - id: label
    type: issue
    add: [{label}]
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
    sync(client, project["id"])
    return project


def label(github: FakeGitHub, number: int, *names: str) -> None:
    """Add labels the way you do on GitHub, outside cdeck."""
    now = github.labels_of(REPO, number)
    github.edit_issue(REPO, number, labels=(*now, *names))


def unlabel(github: FakeGitHub, number: int, name: str) -> None:
    github.edit_issue(
        REPO, number, labels=tuple(x for x in github.labels_of(REPO, number) if x != name)
    )


def runs_of(client: TestClient, project: dict) -> list[dict]:
    """Every Run on the Project's Tasks, Child Tasks too, oldest first."""
    with Session(client.app.state.engine) as session:
        ids = session.exec(select(Task.id).where(Task.project_id == project["id"])).all()
    runs = [r for task_id in ids for r in client.get(f"/api/tasks/{task_id}/runs").json()]
    return sorted(runs, key=lambda r: r["id"])


def task_of(client: TestClient, project: dict, number: int) -> dict:
    state = board(client, project["id"])
    [task] = [
        t
        for column in ("now", "next", "later", "done")
        for t in state[column]
        if t["issue_number"] == number
    ]
    return task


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
    response = client.post(f"/api/tasks/{task['id']}/runs", json={"workflow_id": "a"})
    assert response.status_code == 201, response.text


def test_clashing_workflows_neither_fire(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "a")
    triggered(workflows, "b")
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    assert runs_of(client, project) == []


# --- gains ------------------------------------------------------------------------------------


def test_a_label_you_add_begins_a_run_holding_the_issue_text_and_the_trigger(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    github.edit_issue(REPO, 1, body="It breaks.")
    github.comment(REPO, 1, "Seen on 2.0", author="ann")
    github.comment(REPO, 1, "spam", author="eve", hidden=True)
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    [run] = runs_of(client, project)
    assert (run["workflow_id"], run["state"]) == ("triage", "at_gate")
    assert run["trigger_label"] == "needs-triage"
    assert run["trigger_detected_at"] is not None
    assert run["issue_number"] == 1
    detail = client.get(f"/api/runs/{run['id']}").json()
    assert detail["trigger_label"] == "needs-triage"
    changed = client.get(f"/api/runs/{run['id']}/issue-change").json()
    assert changed == {"changed": False}  # the copy is the Issue's title, body and visible Comments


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
    label(github, 1, "needs-triage")

    sync(client, project["id"])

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


def test_a_label_already_stored_never_fires_even_when_the_trigger_comes_later(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    github.open_issue(REPO, 1, "issue 1", labels=("needs-triage",))
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    sync(client, project["id"])
    triggered(workflows, "triage")  # enabled now, on an Issue that has carried the label since

    sync(client, project["id"])
    sync(client, project["id"])

    assert runs_of(client, project) == []


def test_the_first_sync_of_a_project_fires_nothing_but_a_later_new_issue_does(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    triggered(workflows, "triage")
    github.open_issue(REPO, 1, "issue 1", labels=("needs-triage",))
    project = make_project(client, tmp_path, "mine", github_repo=REPO)  # its first Sync
    assert board(client, project["id"])["sync_status"]["last_synced_at"] is not None
    assert runs_of(client, project) == []

    github.open_issue(REPO, 2, "issue 2", labels=("needs-triage",))
    sync(client, project["id"])

    [run] = runs_of(client, project)
    assert run["issue_number"] == 2


def test_enabled_false_disables_the_trigger(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage", enabled=False)
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    assert runs_of(client, project) == []


def test_a_label_the_trigger_does_not_name_fires_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    label(github, 1, "bug")

    sync(client, project["id"])

    assert runs_of(client, project) == []


def test_an_invalid_file_has_no_live_trigger(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    (workflows / "bad.yaml").write_text(
        "version: 1\nprojects: [mine]\ntrigger: {label: needs-triage}\nsteps: []\n"
    )
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    assert runs_of(client, project) == []


# --- cdeck's own writes -----------------------------------------------------------------------


def test_a_label_cdecks_own_issue_step_wrote_never_fires(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    github.define_labels(REPO, "needs-triage")
    triggered(workflows, "triage")
    write_workflow(workflows, "label", LABELLING, label="needs-triage")
    task = task_of(client, project, 1)
    response = client.post(
        f"/api/tasks/{task['id']}/runs",
        json={
            "workflow_id": "label",
            "approved": {"title": "issue 1", "body": "", "comments": []},
        },
    )
    assert response.status_code == 201, response.text

    done = finished(client, response.json()["id"])

    assert done["state"] == "completed"
    assert github.labels_of(REPO, 1) == ("needs-triage",)
    assert task_of(client, project, 1)["issue_labels"] == ["needs-triage"]  # a Sync followed
    assert [r["workflow_id"] for r in runs_of(client, project)] == ["label"]
    sync(client, project["id"])
    assert [r["workflow_id"] for r in runs_of(client, project)] == ["label"]


def test_a_label_you_add_after_cdecks_own_write_of_it_was_taken_in_fires(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    github.define_labels(REPO, "needs-triage")
    triggered(workflows, "triage")
    write_workflow(workflows, "label", LABELLING, label="needs-triage")
    task = task_of(client, project, 1)
    run = client.post(
        f"/api/tasks/{task['id']}/runs",
        json={"workflow_id": "label", "approved": {"title": "issue 1", "body": "", "comments": []}},
    ).json()
    finished(client, run["id"])
    unlabel(github, 1, "needs-triage")
    sync(client, project["id"])  # seen removed
    label(github, 1, "needs-triage")  # now you add it

    sync(client, project["id"])

    assert [r["workflow_id"] for r in runs_of(client, project)] == ["label", "triage"]


def write_a_label_no_sync_sees(
    client: TestClient, github: FakeGitHub, project: dict, workflows: Path
) -> None:
    """cdeck's Issue step writes `needs-triage` on #1, and no Sync has seen it there yet: the
    one that follows the step fails.
    """
    github.define_labels(REPO, "needs-triage")
    triggered(workflows, "triage")
    write_workflow(workflows, "label", LABELLING, label="needs-triage")
    task = task_of(client, project, 1)
    run = dispatched(client, task["id"], "label", approved_text("issue 1"))
    github.snapshot_failure = "GitHub is down"
    assert finished(client, run["id"])["state"] == "completed"
    github.snapshot_failure = None
    assert github.labels_of(REPO, 1) == ("needs-triage",)
    assert task_of(client, project, 1)["issue_labels"] == []


def begun(client: TestClient, project: dict) -> list[str]:
    """The Workflow of every Run on the Project's Tasks, oldest first."""
    return [r["workflow_id"] for r in runs_of(client, project)]


def test_your_adding_fires_after_cdecks_label_was_removed_before_any_sync_saw_it(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_a_label_no_sync_sees(client, github, project, workflows)
    unlabel(github, 1, "needs-triage")
    sync(client, project["id"])  # sees it gone
    label(github, 1, "needs-triage")  # now you add it

    sync(client, project["id"])

    assert begun(client, project) == ["label", "triage"]


def test_your_adding_fires_after_the_sync_that_saw_cdecks_label_gone_found_the_issue_closed(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_a_label_no_sync_sees(client, github, project, workflows)
    unlabel(github, 1, "needs-triage")
    github.close_issue(REPO, 1)
    sync(client, project["id"])  # sees it gone, on the closed Issue
    github.reopen_issue(REPO, 1)  # no Sync sees it open and without the label
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    assert begun(client, project) == ["label", "triage"]


@pytest.mark.parametrize("task_removed", [False, True])
@pytest.mark.parametrize("name", ["needs-triage", "Needs-Triage"])
def test_a_closed_issue_still_carrying_cdecks_label_does_not_fire_when_reopened(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    task_removed: bool,
    name: str,
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_a_label_no_sync_sees(client, github, project, workflows)
    github.edit_issue(REPO, 1, labels=(name,))  # GitHub may spell it differently
    github.close_issue(REPO, 1, "not_planned" if task_removed else "completed")
    sync(client, project["id"])
    assert (runs_of(client, project) == []) is task_removed  # the Task, and its Runs, are gone
    sync(client, project["id"])
    github.reopen_issue(REPO, 1)

    sync(client, project["id"])

    assert begun(client, project) == ([] if task_removed else ["label"])


def test_your_adding_fires_after_cdecks_label_was_removed_from_a_dismissed_issue(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_a_label_no_sync_sees(client, github, project, workflows)
    assert client.delete(f"/api/tasks/{task_of(client, project, 1)['id']}").status_code == 204
    unlabel(github, 1, "needs-triage")
    sync(client, project["id"])  # sees it gone, on an Issue no Task is linked to
    local = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "again"}).json()
    assert link(client, local["id"], 1).status_code == 200
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    assert begun(client, project) == ["triage"]


@pytest.mark.file_database  # the Issue step runs while a Sync is under way
def test_a_sync_that_began_reading_before_cdecks_write_succeeded_keeps_cdecks_label_from_firing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    github.define_labels(REPO, "needs-triage")
    triggered(workflows, "triage")
    write_workflow(workflows, "label", LABELLING, label="needs-triage")
    task = task_of(client, project, 1)
    # Its own thread: the Sync that follows the step waits for the one under way to end.
    step = Thread(target=client.app.state.runs.look)

    def write_during_the_read() -> None:
        run = dispatched(client, task["id"], "label", approved_text("issue 1"))
        github.snapshot_failure = "GitHub is down"  # for the Sync that follows the step
        step.start()
        wait_until(lambda: get_run(client, run["id"])["state"] == "completed")

    github.during_fetch = write_during_the_read
    assert sync(client, project["id"])["last_error"] is None  # read without the label
    step.join(timeout=10)
    assert not step.is_alive()
    assert github.labels_of(REPO, 1) == ("needs-triage",)
    github.snapshot_failure = None

    sync(client, project["id"])

    assert begun(client, project) == ["label"]


# --- repeats ----------------------------------------------------------------------------------


def test_a_label_that_stays_on_fires_once_and_removing_and_adding_it_again_fires_again(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    label(github, 1, "needs-triage")
    sync(client, project["id"])
    [first] = runs_of(client, project)
    client.post(f"/api/runs/{first['id']}/answer", json={"answer": "go"})
    sync(client, project["id"])
    sync(client, project["id"])
    assert len(runs_of(client, project)) == 1

    unlabel(github, 1, "needs-triage")
    sync(client, project["id"])
    label(github, 1, "needs-triage")
    sync(client, project["id"])

    assert [r["state"] for r in runs_of(client, project)] == ["completed", "at_gate"]


# --- drops ------------------------------------------------------------------------------------


def test_a_gain_on_a_task_with_an_unfinished_run_is_dropped_with_a_note_and_not_queued(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    label(github, 1, "needs-triage")
    sync(client, project["id"])
    [first] = runs_of(client, project)
    unlabel(github, 1, "needs-triage")
    sync(client, project["id"])
    label(github, 1, "needs-triage")  # again, while the first Run is At a Gate

    sync(client, project["id"])

    assert [r["id"] for r in runs_of(client, project)] == [first["id"]]
    task = task_of(client, project, 1)
    [note] = notes_of(client, task["id"])
    assert (note["label"], note["reason"]) == ("needs-triage", "already_has_a_run")
    # Not queued: the Run ends, nothing begins from the dropped gain.
    client.post(f"/api/runs/{first['id']}/answer", json={"answer": "go"})
    sync(client, project["id"])
    assert [r["id"] for r in runs_of(client, project)] == [first["id"]]


def test_a_note_is_dismissed_and_gone(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    triggered(workflows, "other", "second")
    label(github, 1, "needs-triage", "second")  # two at once, on one Task: one begins, one drops
    sync(client, project["id"])
    task = task_of(client, project, 1)
    [note] = notes_of(client, task["id"])

    assert client.delete(f"/api/trigger-notes/{note['id']}").status_code == 204

    assert notes_of(client, task["id"]) == []
    assert client.delete(f"/api/trigger-notes/{note['id']}").status_code == 404


def test_a_gain_on_a_task_in_done_is_dropped_with_a_note(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    task = task_of(client, project, 1)
    moved(client, task["id"], "done")
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    assert runs_of(client, project) == []
    [note] = notes_of(client, task["id"])
    assert note["reason"] == "task_done"


@pytest.mark.parametrize("closed_first", [True, False])
def test_a_gain_on_a_closed_issue_is_dropped_with_a_note(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, closed_first: bool
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    github.close_issue(REPO, 1)
    if closed_first:
        sync(client, project["id"])  # sees it closed, without the label
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    assert runs_of(client, project) == []
    [note] = notes_of(client, task_of(client, project, 1)["id"])
    assert note["reason"] == "task_done"
    assert note["label"] == "needs-triage"
    sync(client, project["id"])  # the label stays on: no gain any more
    assert len(notes_of(client, task_of(client, project, 1)["id"])) == 1


def test_a_gain_on_an_issue_whose_close_is_held_back_begins_no_run(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    github.close_issue(REPO, 1, "not_planned")
    label(github, 1, "needs-triage")
    session_host.listing_failure = "tmux failed"  # the Task's removal waits, its close unrecorded

    sync(client, project["id"])

    assert runs_of(client, project) == []
    task = task_of(client, project, 1)  # kept, outside Done
    assert notes_of(client, task["id"]) == []


def test_a_closed_issue_carrying_cdecks_label_keeps_its_record_and_leaves_no_note(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_a_label_no_sync_sees(client, github, project, workflows)
    github.close_issue(REPO, 1)

    sync(client, project["id"])

    task = task_of(client, project, 1)
    assert task["issue_labels"] == ["needs-triage"]
    assert notes_of(client, task["id"]) == []
    assert begun(client, project) == ["label"]
    with Session(client.app.state.engine) as db:
        assert [r.label for r in db.exec(select(OwnLabel))] == ["needs-triage"]
        assert list(db.exec(select(TriggerFiring))) == []


def test_the_first_sync_leaves_no_note_for_a_closed_issue_already_carrying_the_label(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    github.open_issue(REPO, 1, "issue 1")
    github.snapshot_failure = "GitHub is down"  # the Sync on creating the Project fails
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    github.snapshot_failure = None
    with Session(client.app.state.engine) as db:
        stored = db.get(Project, project["id"])
        assert stored is not None and stored.last_synced_at is None
    triggered(workflows, "triage")
    local = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "mine"}).json()
    assert link(client, local["id"], 1).status_code == 200
    with Session(client.app.state.engine) as db:  # a Task stored without the label
        task = db.get(Task, local["id"])
        assert task is not None
        task.issue_labels = []
        db.add(task)
        db.commit()
    label(github, 1, "needs-triage")
    github.close_issue(REPO, 1)

    sync(client, project["id"])

    assert runs_of(client, project) == []
    assert notes_of(client, local["id"]) == []


def test_a_projects_notes_are_listed_together_and_no_other_projects(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1, 2)
    (tmp_path / "other").mkdir()
    other = make_project(client, tmp_path / "other", "other")
    triggered(workflows, "triage")
    for number in (1, 2):
        moved(client, task_of(client, project, number)["id"], "done")
    label(github, 1, "needs-triage")
    label(github, 2, "needs-triage")
    sync(client, project["id"])
    first, second = (task_of(client, project, n)["id"] for n in (1, 2))

    listed_notes = client.get(f"/api/projects/{project['id']}/trigger-notes").json()

    assert [n["task_id"] for n in listed_notes] == [first, second]
    assert client.get(f"/api/projects/{other['id']}/trigger-notes").json() == []
    assert client.get("/api/projects/9999/trigger-notes").status_code == 404
    assert client.delete(f"/api/trigger-notes/{listed_notes[0]['id']}").status_code == 204
    after = client.get(f"/api/projects/{project['id']}/trigger-notes").json()
    assert [n["task_id"] for n in after] == [second]


def test_a_gain_whose_workflow_cannot_be_dispatched_is_dropped_with_its_reason(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    write_workflow(
        workflows,
        "build",
        "version: 1\nprojects: [mine]\ntrigger: {label: build}\n"
        "steps:\n  - {id: b, type: agent, prompt: Build it.}\n",
    )  # it changes files, and Parallel Sessions are off
    label(github, 1, "build")

    sync(client, project["id"])

    assert runs_of(client, project) == []
    [note] = notes_of(client, task_of(client, project, 1)["id"])
    assert note["reason"] == "workflow_unusable"
    assert "Parallel Sessions" in note["message"]


# --- many at once, downtime ---------------------------------------------------------------------


def test_every_match_gets_its_own_run_queued_in_issue_number_order(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 3, 1, 2)
    triggered(workflows, "triage")
    for number in (3, 1, 2):
        label(github, number, "needs-triage")

    sync(client, project["id"])

    runs = runs_of(client, project)
    assert [r["issue_number"] for r in runs] == [1, 2, 3]
    assert [r["trigger_label"] for r in runs] == ["needs-triage"] * 3


def test_a_gain_seen_after_failed_syncs_still_fires_with_the_text_as_read_at_detection(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    label(github, 1, "needs-triage")
    github.failure = "GitHub is down"
    sync(client, project["id"])
    sync(client, project["id"])
    assert runs_of(client, project) == []
    github.failure = None
    github.edit_issue(REPO, 1, title="Renamed", body="Late text")

    sync(client, project["id"])

    [run] = runs_of(client, project)
    assert run["task_title"] == "Renamed"
    github.edit_issue(REPO, 1, title="Edited after")
    assert client.get(f"/api/runs/{run['id']}").json()["task_title"] == "Renamed"


def test_a_gain_whose_comments_cannot_be_read_waits_for_the_next_sync(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    triggered(workflows, "triage")
    label(github, 1, "needs-triage")
    github.during_fetch = lambda: setattr(github, "failure", "comments unreadable")

    assert sync(client, project["id"])["last_error"] is None  # the Sync itself went well
    assert runs_of(client, project) == []
    github.failure = None
    sync(client, project["id"])

    [run] = runs_of(client, project)
    assert run["trigger_label"] == "needs-triage"
    assert task_of(client, project, 1)["issue_labels"] == ["needs-triage"]


def test_a_file_whose_name_cannot_identify_a_workflow_has_no_live_trigger_and_clashes_with_none(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1, 2)
    triggered(workflows, "my triage")
    label(github, 1, "needs-triage")

    sync(client, project["id"])

    assert runs_of(client, project) == []
    assert notes_of(client, task_of(client, project, 1)["id"]) == []  # no firing was recorded

    triggered(workflows, "valid")
    label(github, 2, "needs-triage")
    sync(client, project["id"])

    states = {w["id"]: w["trigger_state"] for w in client.get("/api/workflows").json()}
    assert states == {"my triage": None, "valid": "live"}
    wait_until(lambda: len(runs_of(client, project)) == 1)
