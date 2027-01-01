"""Workflows run on Local Tasks: `{{ task }}` holds the title, body, Notes and Comments (#535)."""

import re
from pathlib import Path

import stand_in_claude
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import TRIAGE, dispatch, dispatched, finished
from test_agent_step_runs import linked_task, succeeds
from test_projects import make_project
from test_sync import REPO
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

AGENT = {"X-Cdeck-Author": "agent"}

TASK_TEXT = TRIAGE.replace("{{{{ issue }}}}", "{{{{ task }}}}")
ALIAS_TEXT = TRIAGE  # `{{ issue }}` is another name for it

GATE_THEN_AGENT = TASK_TEXT.replace(
    "steps:\n",
    "steps:\n  - id: wait\n    type: gate\n    message: Go?\n    answers: [go, no]\n",
)

FAILS_ON_TEXT = TASK_TEXT.replace(
    "    changes_files: false\n",
    "    changes_files: false\n    fails_on: {{outcome: [needs_info]}}\n",
)

ISSUE_STEP = """\
version: 1
projects: [mine]
steps:
  - id: say
    type: issue
    comment: hello
"""


def note(client: TestClient, task_id: int, text: str, **kwargs) -> None:
    response = client.post(f"/api/tasks/{task_id}/notes", json={"text": text}, **kwargs)
    assert response.status_code == 201, response.text


def local_task(client: TestClient, tmp_path: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    return make_task(client, project["id"], "Fix the thing", body="It <!-- hidden -->breaks.")


def prompt_of(claude: Path) -> str:
    [call] = stand_in_claude.calls(claude)
    return call["stdin"]


def shown(client: TestClient, task_id: int, workflow_id: str = "triage") -> dict:
    return client.get(f"/api/tasks/{task_id}/workflows/{workflow_id}/sheet").json()["approved"]


def test_task_gives_a_local_tasks_title_body_and_notes_with_who_wrote_each(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    note(client, task["id"], "my thought")
    note(client, task["id"], "a brief <!-- x -->here", headers=AGENT)
    write_workflow(workflows, "triage", TASK_TEXT, projects="mine")
    succeeds(claude)

    finished(client, dispatched(client, task["id"], "triage")["id"])

    prompt = prompt_of(claude)
    assert 'Triage "Fix the thing".' in prompt
    assert f"Task T-{task['id']}: Fix the thing" in prompt
    assert "It breaks." in prompt
    assert re.search(r"Note \d+ by the user:\nmy thought", prompt)
    assert re.search(r"Note \d+ by an Agent:\na brief here", prompt)
    assert "hidden" not in prompt and "<!--" not in prompt


def test_issue_is_another_name_for_task_and_works_on_a_local_task(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "triage", ALIAS_TEXT, projects="mine")
    succeeds(claude)

    finished(client, dispatched(client, task["id"], "triage")["id"])

    assert "It breaks." in prompt_of(claude)


def test_a_linked_tasks_text_has_its_notes_before_the_issues_comments(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = linked_task(client, github, tmp_path)
    github.comment(REPO, 1, "Me too", author="octocat")
    note(client, task["id"], "check the logs")
    write_workflow(workflows, "triage", TASK_TEXT, projects="alpha")
    succeeds(claude)

    finished(client, dispatched(client, task["id"], "triage", shown(client, task["id"]))["id"])

    prompt = prompt_of(claude)
    assert "Issue #1: issue 1" in prompt
    assert prompt.index("by the user:\ncheck the logs") < prompt.index(
        "Comment by octocat:\nMe too"
    )


def test_the_sheet_shows_a_local_tasks_text_with_its_notes(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    note(client, task["id"], "my thought")
    write_workflow(workflows, "triage", TASK_TEXT, projects="mine")
    [held] = client.get(f"/api/tasks/{task['id']}/notes").json()

    assert shown(client, task["id"]) == {
        "title": "Fix the thing",
        "body": "It <!-- hidden -->breaks.",
        "comments": [],
        "notes": [
            {
                "id": held["id"],
                "author": "user",
                "text": "my thought",
                "category": None,
                "superseded_by": None,
            }
        ],
    }


def test_dispatch_on_a_linked_task_is_refused_if_a_note_was_added_since_it_was_shown(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = linked_task(client, github, tmp_path)
    write_workflow(workflows, "triage", TASK_TEXT, projects="alpha")
    seen = shown(client, task["id"])
    note(client, task["id"], "added after it was shown")

    response = dispatch(client, task["id"], "triage", seen)

    assert (response.status_code, response.json()["reason"]) == (409, "issue_changed")


def test_dispatch_on_a_local_task_is_refused_if_the_text_changed_since_it_was_shown(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "triage", TASK_TEXT, projects="mine")
    seen = shown(client, task["id"])
    note(client, task["id"], "added after it was shown")

    response = dispatch(client, task["id"], "triage", seen)

    assert (response.status_code, response.json()["reason"]) == (409, "issue_changed")
    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []


def test_dispatch_on_a_local_task_with_the_shown_text_begins_a_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    note(client, task["id"], "my thought")
    write_workflow(workflows, "triage", TASK_TEXT, projects="mine")
    succeeds(claude)

    assert dispatch(client, task["id"], "triage", shown(client, task["id"])).status_code == 201


def test_a_run_holds_the_text_it_was_approved_with_and_not_later_notes_or_edits(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    note(client, task["id"], "before")
    write_workflow(workflows, "triage", GATE_THEN_AGENT, projects="mine")
    succeeds(claude)
    run = dispatched(client, task["id"], "triage")
    note(client, task["id"], "after")
    client.patch(f"/api/tasks/{task['id']}", json={"body": "edited later"})

    client.post(f"/api/runs/{run['id']}/answer", json={"answer": "go"})
    finished(client, run["id"])

    prompt = prompt_of(claude)
    assert "It breaks." in prompt and "before" in prompt
    assert "after" not in prompt and "edited later" not in prompt


def test_a_workflow_with_an_issue_step_is_not_offered_for_a_local_task_and_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "with-issue", ISSUE_STEP)

    [entry] = [w for w in listed(client, task["id"]) if w["id"] == "with-issue"]
    response = dispatch(client, task["id"], "with-issue")

    assert entry["usable"] is False
    assert "Issue step" in entry["unusable_reason"]
    assert (response.status_code, response.json()["reason"]) == (409, "workflow_unusable")
    assert "Issue step" in response.json()["message"]


def test_a_workflow_that_names_the_issue_text_is_usable_on_a_local_task(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "triage", ALIAS_TEXT, projects="mine")

    [entry] = [w for w in listed(client, task["id"]) if w["id"] == "triage"]

    assert entry["usable"] is True


def test_dispatch_on_a_local_task_needs_the_text_it_approves_as_a_linked_one_does(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "triage", TASK_TEXT, projects="mine")

    response = client.post(f"/api/tasks/{task['id']}/runs", json={"workflow_id": "triage"})

    assert (response.status_code, response.json()["reason"]) == (422, "approval_required")
    assert client.get(f"/api/tasks/{task['id']}/runs").json() == []


def test_retry_on_a_local_task_needs_the_text_they_approve(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = local_task(client, tmp_path)
    write_workflow(workflows, "triage", FAILS_ON_TEXT, projects="mine")
    succeeds(claude)
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert run["state"] == "failed"

    retried = client.post(f"/api/runs/{run['id']}/retry", json={})
    note(client, task["id"], "added after the failure")
    stale = client.post(
        f"/api/runs/{run['id']}/retry",
        json={"approved": client.get(f"/api/runs/{run['id']}/text").json() | {"notes": []}},
    )

    assert (retried.status_code, retried.json()["reason"]) == (422, "approval_required")
    assert (stale.status_code, stale.json()["reason"]) == (409, "issue_changed")
