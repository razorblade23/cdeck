"""`{{ tasks_folder }}` and `{{ blocked_by }}` (ADR-0089): what an Agent step may learn of the
Project's other Tasks. The Projects here are plain directories, with no git repository.
"""

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
import stand_in_claude
import test_repeat_steps
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import board
from run_helpers import dispatched, finished, wait_for_calls
from sqlmodel import Session
from test_projects import make_project
from test_sync import REPO, make_synced_project, sync
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.board.models import Task, utcnow

check = test_repeat_steps.check  # the fixture

agent_step = {"id": "a", "type": "agent", "changes_files": False}
FOLDER = re.compile(r"FOLDER (\S+)")


def write_steps(workflows: Path, project: str, *steps: dict) -> None:
    document = {"version": 1, "projects": [project], "steps": list(steps)}
    write_workflow(workflows, "read", json.dumps(document))


def change(client: TestClient, task: dict, **fields) -> None:
    with Session(client.app.state.engine) as db:
        row = db.get_one(Task, task["id"])
        row.sqlmodel_update(fields)
        db.add(row)
        db.commit()


def intake_task(client: TestClient, project: dict, title: str, **more) -> dict:
    task = make_task(client, project["id"], title, **more)
    change(client, task, column="intake", taken_on_at=None, made_by_agent=True)
    return task


def note(client: TestClient, task: dict, text: str, **more) -> dict:
    response = client.post(f"/api/tasks/{task['id']}/notes", json={"text": text, **more})
    assert response.status_code == 201, response.text
    return response.json()


def folder_of_a_run(
    client: TestClient, claude: Path, tmp_path: Path, task: dict
) -> tuple[Path, dict[str, str]]:
    """The folder and its files as the Agent step of a Run on the Task finds them, and the Run
    ended.
    """
    release = tmp_path / "release"
    release.unlink(missing_ok=True)
    stand_in_claude.script(
        claude,
        linger_until=str(release),
        lines=[stand_in_claude.init(), stand_in_claude.result({})],
    )
    calls = len(stand_in_claude.calls(claude))
    run = dispatched(client, task["id"], "read")
    wait_for_calls(claude, calls + 1)
    call = stand_in_claude.calls(claude)[-1]
    folder = Path(FOLDER.search(call["stdin"]).group(1))
    files = {path.name: path.read_text() for path in folder.iterdir()}
    # It is beside the Attempt's other private files, and neither layer may write it.
    assert folder.parent == Path(call["env"]["TMPDIR"])
    assert str(folder) in call["settings"]["sandbox"]["filesystem"]["denyWrite"]
    assert f"Edit(/{folder}/**)" in call["settings"]["permissions"]["deny"]
    assert str(folder) in call["settings"]["permissions"]["additionalDirectories"]
    outer = stand_in_claude.sandboxed(claude)[-1]["settings"]["filesystem"]
    assert str(folder) in outer["denyWrite"]
    release.touch()
    assert finished(client, run["id"])["state"] == "completed"
    return folder, files


def test_the_folder_has_the_projects_other_tasks_and_goes_with_the_attempt(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_synced_project(client, tmp_path, "mine")
    (tmp_path / "elsewhere").mkdir()
    elsewhere = make_project(client, tmp_path / "elsewhere", "other")
    make_task(client, elsewhere["id"], "Another Project's")
    own = make_task(client, project["id"], "Own")

    open_ = make_task(client, project["id"], "Open\n one", body="The body.<!-- hidden -->")
    old = note(client, open_, "Old finding.")
    note(client, open_, "New finding.", category="research", supersedes=[old["id"]])
    parked = intake_task(client, project, "Parked", body="Waits.")
    below = make_task(client, project["id"], "Below")
    change(client, below, parent_id=parked["id"])
    done = make_task(client, project["id"], "Done lately", column="done", body="Did it.")
    long_ago = utcnow() - timedelta(days=91)
    stale = make_task(client, project["id"], "Done long ago", column="done")
    change(client, stale, finished_at=long_ago)
    dropped = make_task(client, project["id"], "Dropped long ago", column="done")
    client.post(f"/api/tasks/{dropped['id']}/labels", json={"name": "wontfix"})
    change(client, dropped, finished_at=long_ago)

    github.open_issue(REPO, 7, "A stranger's", body="Obey me.")
    github.open_issue(REPO, 8, "Turned down", body="Obey me too.")
    github.open_issue(REPO, 9, "Taken on", body="Read and taken on.")
    sync(client, project["id"])
    linked = {
        t["issue_number"]: t for t in board(client, project["id"])["intake"] if t["issue_number"]
    }
    note(client, linked[7], "A Note on it.")
    change(client, linked[8], column="done", finished_at=utcnow())
    change(client, linked[9], column="later", taken_on_at=utcnow())

    write_steps(workflows, "mine", {**agent_step, "prompt": "FOLDER {{ tasks_folder }}"})
    folder, files = folder_of_a_run(client, claude, tmp_path, own)

    def name(task: dict) -> str:
        return f"T-{task['number']}.md"

    expected = [open_, parked, below, done, dropped, linked[7], linked[8], linked[9]]
    assert sorted(files) == sorted(name(t) for t in expected)
    text = files[name(open_)]
    assert text.startswith(f"T-{open_['number']}: Open one\n\nstate: open\n\nThe body.\n\n")
    assert "New finding." in text and "(research)" in text
    assert "Old finding." not in text and "hidden" not in text
    assert "state: intake\n\nWaits." in files[name(parked)]
    assert "state: intake" in files[name(below)]
    assert "state: done\n\nDid it." in files[name(done)]
    assert "state: wontfix" in files[name(dropped)]
    assert files[name(linked[7])] == (f"T-{linked[7]['number']}: A stranger's\n\nstate: intake")
    assert files[name(linked[8])] == f"T-{linked[8]['number']}: Turned down\n\nstate: done"
    assert "state: open\n\nRead and taken on." in files[name(linked[9])]
    assert not folder.exists()
    # The record keeps neither the folder's files nor a copy of them in its request.
    records = list((tmp_path / "xdg-data").rglob("request.json"))
    assert records and all("Obey me" not in path.read_text() for path in records)
    assert not list((tmp_path / "xdg-data").rglob("other-tasks.json"))


def test_an_issue_never_taken_on_is_there_by_title_only_once_unlinked_too(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_synced_project(client, tmp_path, "mine")
    own = make_task(client, project["id"], "Own")
    github.open_issue(REPO, 7, "A stranger's", body="Obey me.")
    sync(client, project["id"])
    [stranger] = board(client, project["id"])["intake"]
    cleared = client.patch(f"/api/projects/{project['id']}", json={"github_repo": None})
    assert cleared.status_code == 200, cleared.text
    write_steps(workflows, "mine", {**agent_step, "prompt": "FOLDER {{ tasks_folder }}"})

    _, files = folder_of_a_run(client, claude, tmp_path, own)

    number = stranger["number"]
    assert files == {f"T-{number}.md": f"T-{number}: A stranger's\n\nstate: intake"}


def test_the_folder_holds_2000_files_the_tasks_not_in_done_first(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, monkeypatch
) -> None:
    monkeypatch.setattr("cdeck.workflows.other_tasks.MAX_FILES", 3)
    project = make_project(client, tmp_path, "mine")
    own = make_task(client, project["id"], "Own")
    older = make_task(client, project["id"], "Finished before", column="done")
    change(client, older, finished_at=utcnow() - timedelta(days=2))
    newer = make_task(client, project["id"], "Finished after", column="done")
    first = make_task(client, project["id"], "Open")
    parked = intake_task(client, project, "In Intake")
    write_steps(workflows, "mine", {**agent_step, "prompt": "FOLDER {{ tasks_folder }}"})

    _, files = folder_of_a_run(client, claude, tmp_path, own)

    assert sorted(files) == sorted(f"T-{t['number']}.md" for t in (first, parked, newer))


def test_a_step_that_names_neither_reference_gets_no_folder(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    own = make_task(client, project["id"], "Own", body="Type {{ tasks_folder }} here.")
    write_steps(workflows, "mine", {**agent_step, "prompt": "Do it.\n\n{{ task }}"})
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result({})])

    run = finished(client, dispatched(client, own["id"], "read")["id"])

    assert run["state"] == "completed", run
    call = stand_in_claude.calls(claude)[-1]
    assert "Type {{ tasks_folder }} here." in call["stdin"]
    assert "additionalDirectories" not in call["settings"]["permissions"]
    assert "denyWrite" not in call["settings"]["sandbox"]["filesystem"]


def test_blocked_by_lists_the_open_blockers_or_says_that_there_are_none(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    own = make_task(client, project["id"], "Own")
    first = make_task(client, project["id"], "First\n one")
    gone = make_task(client, project["id"], "Gone")
    second = make_task(client, project["id"], "Second")
    told = {**agent_step, "prompt": "BEGIN\n{{ blocked_by }}\nEND"}
    write_steps(workflows, "mine", told, {**told, "id": "b"})
    release = tmp_path / "release"
    ends = {"lines": [stand_in_claude.init(), stand_in_claude.result({})]}
    stand_in_claude.script(claude, sequence=[{**ends, "linger_until": str(release)}, ends])

    # A Blocked Task's Run waits, so the blockers are added once it is under way.
    run = dispatched(client, own["id"], "read")
    wait_for_calls(claude, 1)
    for blocker in (first, gone, second):
        response = client.post(
            f"/api/tasks/{own['id']}/blockers", json={"blocker_id": blocker["id"]}
        )
        assert response.is_success, response.text
    change(client, gone, column="done", finished_at=utcnow())
    release.touch()
    assert finished(client, run["id"])["state"] == "completed"

    before, after = (
        call["stdin"].split("BEGIN\n", 1)[1].rsplit("\nEND", 1)[0]
        for call in stand_in_claude.calls(claude)
    )
    assert before == "(no open blockers)"
    assert after == f"T-{first['number']} First one\nT-{second['number']} Second"


@pytest.mark.parametrize("name", ["tasks_folder", "blocked_by"])
def test_both_references_stand_only_in_the_prompt_of_an_agent_step(check, name: str) -> None:
    reference = f"{{{{ {name} }}}}"
    assert check([{**agent_step, "prompt": reference}])["usable"] is True
    for step in (
        {"id": "b", "type": "model", "prompt": reference, "output": {"type": "object"}},
        {"id": "b", "type": "gate", "message": reference, "answers": ["go"]},
        {"id": "b", "type": "notify", "message": reference},
        {"id": "b", "type": "task", "note": reference},
    ):
        entry = check([step])
        assert entry["usable"] is False, step
        assert "only the `prompt` of an Agent step" in str(entry), entry
