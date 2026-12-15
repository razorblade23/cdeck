"""Issue steps: labels and a Comment written to the Task's Issue, and nothing else (ADR-0010)."""

import re
from pathlib import Path

import stand_in_claude
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import link, open_and_sync
from run_helpers import GOOD_OUTPUT, approved_text, dispatch, dispatched, finished
from task_ids import forget_the_task_sequence
from test_projects import make_project
from test_sync import REPO, make_synced_project, sync
from test_tasks import board, make_task
from workflow_helpers import write_workflow

ASK = """\
version: 1
projects: [mine]
steps:
  - id: ask
    type: issue
    add: [needs-info]
    remove: [triage]
    comment: "Need more on {{{{ task.title }}}}. @someone and @{team} please look."
""".format(team="org/team")


def issue_run(client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, text=ASK):
    """A Linked Task on issue 1, labelled `triage`, and a Run of the Workflow `text` dispatched."""
    github.define_labels(REPO, "needs-info")
    github.open_issue(REPO, 1, "issue 1", labels=("triage",))
    project = make_project(client, tmp_path, "mine", github_repo=REPO)
    [task] = _sync_one(client, project)
    write_workflow(workflows, "ask", text)
    run = dispatched(client, task["id"], "ask", approved_text("issue 1"))
    return project, task, run


def _sync_one(client: TestClient, project: dict) -> list[dict]:
    sync(client, project["id"])
    return board(client, project["id"])["later"]


def labels_of(client: TestClient, project: dict) -> list[str]:
    [task] = board(client, project["id"])["later"]
    return task["issue_labels"]


def test_the_step_adds_and_removes_labels_and_comments_and_a_sync_follows(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project, task, run = issue_run(client, github, tmp_path, workflows)
    assert labels_of(client, project) == ["triage"]  # nothing is written at Dispatch

    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert [(s["key"], s["state"]) for s in done["steps"]] == [("ask", "succeeded")]
    kinds = [write[0] for write in github.writes]
    assert kinds == ["add_labels", "remove_labels", "post_comment"]
    assert github.writes[0][1:] == (REPO, 1, ("needs-info",))
    assert github.writes[1][1:] == (REPO, 1, ("triage",))
    # The board learns of it only through a Sync, which followed the step.
    assert labels_of(client, project) == ["needs-info"]
    assert github.is_open(REPO, 1)


def test_the_comment_has_a_visible_line_and_a_hidden_marker_and_notifies_nobody(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, task, run = issue_run(client, github, tmp_path, workflows)
    finished(client, run["id"])

    [body] = [w[3] for w in github.writes if w[0] == "post_comment"]

    assert body.startswith(f"Need more on {task['title']}. @​someone and @​org/team please")
    assert re.search(rf"<!-- cdeck run={run['id']} step=ask created=[0-9T:.-]+ -->", body)
    visible = [line for line in body.splitlines() if not line.startswith("<!--")]
    assert any("cdeck" in line and f"Run {run['id']}" in line for line in visible)


def test_repeating_the_step_in_the_run_writes_no_second_comment_and_no_second_label(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = issue_run(client, github, tmp_path, workflows)
    finished(client, run["id"])
    # cdeck was stopped halfway through the step and re-executes it (ADR-0015).
    with client.app.state.engine.begin() as connection:
        connection.exec_driver_sql("UPDATE run SET state = 'running', finished_at = NULL")
        connection.exec_driver_sql("UPDATE step SET state = 'running', finished_at = NULL")

    again = finished(client, run["id"])

    assert again["state"] == "completed"
    assert [w[0] for w in github.writes].count("post_comment") == 1
    assert len(github.comments(REPO, 1).visible) == 1
    assert github.labels_of(REPO, 1) == ("needs-info",)


def test_a_run_reusing_the_id_of_a_deleted_one_posts_its_own_comment(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project, task, run = issue_run(client, github, tmp_path, workflows)
    finished(client, run["id"])
    # Deleting the Task removes its Runs with it. Linking a new Task to the Issue takes it back.
    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204
    forget_the_task_sequence(client)
    local = make_task(client, project["id"], "issue 1")
    assert link(client, local["id"], 1).status_code == 200
    task = client.get(f"/api/tasks/{local['id']}").json()
    comments = [{"author": c.author, "text": c.body} for c in github.comments(REPO, 1).visible]
    again = dispatched(client, task["id"], "ask", approved_text("issue 1", comments=comments))
    assert again["id"] == run["id"]

    done = finished(client, again["id"])

    assert done["state"] == "completed"
    assert [w[0] for w in github.writes].count("post_comment") == 2
    assert len(github.comments(REPO, 1).visible) == 2


def test_a_label_the_repo_lacks_fails_the_step_before_anything_is_written(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    text = ASK.replace("needs-info", "no-such-label")

    _, _, run = issue_run(client, github, tmp_path, workflows, text)
    done = finished(client, run["id"])

    assert done["state"] == "failed"
    step = done["steps"][0]
    assert (step["state"], step["failure_reason"]) == ("failed", "label_missing")
    assert "no-such-label" in step["failure_message"]
    assert github.writes == []


def test_an_issue_closed_before_the_step_writes_cancels_the_run_and_writes_nothing(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project, _, run = issue_run(client, github, tmp_path, workflows)
    github.close_issue(REPO, 1)
    sync(client, project["id"])

    done = finished(client, run["id"])

    # The close moves the Task to Done, which Cancels its Run (#230) before the step could fail.
    assert (done["state"], done["cancelled_by"]) == ("cancelled", "task_done")
    assert github.writes == []


def test_a_cancel_arriving_between_the_commit_and_the_writes_lets_no_write_land(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, monkeypatch
) -> None:
    _, _, run = issue_run(client, github, tmp_path, workflows)
    real_repo_labels = github.repo_labels

    def cancelled_meanwhile(repo: str):
        # The step has committed and is about to write; the user cancels just then.
        labels = real_repo_labels(repo)
        if client.get(f"/api/runs/{run['id']}").json()["state"] != "cancelled":
            assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
        return labels

    monkeypatch.setattr(github, "repo_labels", cancelled_meanwhile)

    done = finished(client, run["id"])

    assert (done["state"], done["cancelled_by"]) == ("cancelled", "user")
    assert [s["state"] for s in done["steps"]] == ["cancelled"]
    assert github.writes == []


def test_a_failure_of_github_fails_the_run_and_is_not_retried(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = issue_run(client, github, tmp_path, workflows)
    github.failure = "GitHub says no."

    done = finished(client, run["id"])

    assert done["state"] == "failed"
    step = done["steps"][0]
    assert (step["state"], step["failure_reason"]) == ("failed", "github_failed")
    assert "GitHub says no." in step["failure_message"]
    assert github.writes == []


def test_a_step_that_follows_an_agent_step_comments_what_it_returned(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = """\
version: 1
projects: [mine]
steps:
  - id: triage
    type: agent
    skill: mattpocock-skills:triage
    changes_files: false
    prompt: Triage it.
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {type: string, enum: [needs_info]}
        comment: {type: string}
  - id: say
    type: issue
    comment: "{{ triage.comment }}"
"""
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )

    _, _, run = issue_run(client, github, tmp_path, workflows, text)
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert [w[0] for w in github.writes] == ["post_comment"]
    assert github.writes[0][3].startswith("What version?")


def test_a_workflow_with_an_issue_step_is_refused_at_dispatch_on_a_local_task(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "ask", ASK)

    response = dispatch(client, task["id"], "ask")

    assert response.status_code == 409
    assert response.json()["reason"] == "workflow_unusable"
    assert "Local" in response.json()["message"]


def test_an_issue_step_is_no_longer_refused_as_unbuilt(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project = make_synced_project(client, tmp_path, "mine")
    github.define_labels(REPO, "needs-info")
    [task] = open_and_sync(client, github, project, 1)
    write_workflow(workflows, "ask", ASK)

    response = dispatch(client, task["id"], "ask", approved_text("issue 1"))

    assert response.status_code == 201
