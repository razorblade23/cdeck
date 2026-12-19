"""A failed Step fails the Run, and Retry from it begins a new Attempt (ADR-0013, ADR-0015)."""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from httpx2 import Response
from run_helpers import (
    GOOD_OUTPUT,
    TRIAGE,
    TRIAGE_LOCAL,
    approved_text,
    dispatched,
    finished,
    get_run,
    run_approval,
)
from sqlmodel import Session
from test_agent_step_runs import linked_task, succeeds
from test_file_changing_steps import BUILD, BUILD_THEN_BUILD, script, wait_until_called
from test_issue_steps import issue_run
from test_projects import make_project
from test_sync import REPO
from test_sync_timer import wait_until
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import CHANGES_FILES, write_workflow
from worktree_helpers import switched_on, updated

from cdeck.github import GitHubError
from cdeck.workflows import runs as runs_module
from cdeck.workflows.models import Step

FAILS_ON_LINE = "    changes_files: false\n    fails_on: {{outcome: [needs_info]}}\n"
FAILS_ON = TRIAGE_LOCAL.replace("    changes_files: false\n", FAILS_ON_LINE)
FAILS_ON_LINKED = TRIAGE.replace("    changes_files: false\n", FAILS_ON_LINE)


ANOTHER_RUN = "This Task already has an unfinished Run."


def retry(client: TestClient, run_id: int, **body) -> Response:
    if "approved" not in body and (approved := run_approval(client, run_id)) is not None:
        body["approved"] = approved
    return client.post(f"/api/runs/{run_id}/retry", json=body)


def failed_run(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", FAILS_ON, projects="mine")
    task = make_task(client, project["id"])
    succeeds(claude)
    return finished(client, dispatched(client, task["id"], "triage")["id"])


def test_an_outcome_named_in_fails_on_fails_the_step_and_the_run_and_says_why(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)

    assert done["state"] == "failed"
    [step] = done["steps"]
    assert (step["state"], step["failure_reason"]) == ("failed", "fails_on")
    assert "outcome" in step["failure_message"] and "needs_info" in step["failure_message"]
    assert step["attempts"][0]["state"] == "failed"
    assert step["output"] == GOOD_OUTPUT  # kept, to show what the Agent said


def test_an_outcome_not_named_in_fails_on_goes_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", FAILS_ON, projects="mine")
    task = make_task(client, project["id"])
    succeeds(claude, {"outcome": "ready_for_agent", "comment": "ok"})

    done = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert done["state"] == "completed"


def test_retry_begins_a_new_attempt_with_its_own_conversation_and_raised_limits(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)
    client.app.state.runs.look()
    assert len(stand_in_claude.calls(claude)) == 1  # nothing retried by itself
    succeeds(claude, {"outcome": "ready_for_agent", "comment": "ok"})

    response = retry(client, done["id"], limits={"usd": 9.5, "minutes": 60})

    assert response.status_code == 200, response.text
    running = response.json()
    assert running["state"] == "running"
    [step] = running["steps"]
    assert (step["state"], step["failure_reason"], step["output"]) == ("running", None, None)
    first, second = step["attempts"]
    assert (first["number"], first["state"]) == (1, "failed")
    assert (second["number"], second["state"]) == (2, "running")
    assert second["conversation_id"] != first["conversation_id"]
    assert (second["limits"]["usd"], second["limits"]["minutes"]) == (9.5, 60)
    assert first["limits"]["usd"] == 5.0

    again = finished(client, done["id"])

    assert again["state"] == "completed"
    assert [a["state"] for a in again["steps"][0]["attempts"]] == ["failed", "succeeded"]
    assert again["steps"][0]["attempts"][1]["cost_usd"] == 0.0123
    assert len(stand_in_claude.calls(claude)) == 2


def test_retry_without_new_limits_keeps_those_the_attempt_had(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)

    running = retry(client, done["id"]).json()

    assert running["steps"][0]["attempts"][1]["limits"] == done["steps"][0]["attempts"][0]["limits"]


def test_retry_refuses_non_positive_limits_and_a_run_that_is_running(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)

    assert retry(client, done["id"], limits={"usd": 0}).status_code == 422
    assert retry(client, done["id"], limits={"minutes": -1}).status_code == 422
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    assert retry(client, done["id"]).status_code == 200
    again = retry(client, done["id"])
    assert (again.status_code, again.json()["reason"]) == (409, "run_not_retryable")
    assert retry(client, 999).status_code == 404


def test_retry_refuses_while_the_task_has_another_unfinished_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    dispatched(client, done["task_id"], "triage")

    response = retry(client, done["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_unfinished")
    assert get_run(client, done["id"])["state"] == "failed"


def test_a_run_read_says_whether_a_retry_is_offered_and_why_not(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)

    offered = get_run(client, done["id"])["retry"]
    assert offered["offered"] is True
    assert offered["step_key"] == done["steps"][0]["key"]
    assert offered["limit_names"] == ["minutes", "usd", "turns"]
    assert offered["base_limits"] == done["steps"][0]["attempts"][-1]["limits"]
    assert offered["brings_children"] is False

    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    newer = dispatched(client, done["task_id"], "triage")
    refused = {"offered": False, "refusal": {"code": "task_occupied", "message": ANOTHER_RUN}}
    assert get_run(client, done["id"])["retry"] == refused
    listed = {r["id"]: r for r in client.get(f"/api/tasks/{done['task_id']}/runs").json()}
    assert listed[done["id"]]["retry"] == refused
    assert listed[newer["id"]]["retry"]["refusal"]["code"] == "run_state"


def test_retry_on_a_linked_task_is_an_approval_that_checks_the_issue_as_dispatch_does(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = linked_task(client, github, tmp_path)
    write_workflow(workflows, "triage", FAILS_ON_LINKED, projects="alpha")
    succeeds(claude)
    run = dispatched(client, task["id"], "triage", approved_text("issue 1", ""))
    assert finished(client, run["id"])["state"] == "failed"

    no_approval = retry(client, run["id"])
    assert (no_approval.status_code, no_approval.json()["reason"]) == (422, "approval_required")
    github.edit_issue(REPO, 1, body="Changed after the failure")
    stale = retry(client, run["id"], approved=approved_text("issue 1", ""))
    assert (stale.status_code, stale.json()["reason"]) == (409, "issue_changed")
    assert get_run(client, run["id"])["state"] == "failed"
    assert len(stand_in_claude.calls(claude)) == 1

    succeeds(claude, {"outcome": "ready_for_agent", "comment": "ok"})
    ok = retry(client, run["id"], approved=approved_text("issue 1", "Changed after the failure"))

    assert ok.status_code == 200, ok.text
    assert finished(client, run["id"])["state"] == "completed"
    assert "Changed after the failure" in stand_in_claude.calls(claude)[1]["stdin"]


def test_retry_of_a_failed_issue_step_writes_again_and_carries_the_run_on(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = issue_run(client, github, tmp_path, workflows)
    github.failure = "GitHub says no."
    assert finished(client, run["id"])["steps"][0]["failure_reason"] == "github_failed"
    github.failure = None

    assert retry(client, run["id"]).json()["reason"] == "approval_required"
    response = retry(client, run["id"], approved=approved_text("issue 1"))

    assert response.status_code == 200, response.text
    assert response.json()["steps"][0]["state"] == "running"
    done = finished(client, run["id"])
    assert (done["state"], done["steps"][0]["state"]) == ("completed", "succeeded")
    assert len(done["steps"]) == 1
    assert [w[0] for w in github.writes][-1] == "post_comment"


def test_a_failure_on_retry_sends_the_failed_notification_again(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    push_sender,
    monkeypatch,
) -> None:
    register(client)
    # GitHub refuses the Comment on every try.
    _, _, run = issue_run(client, github, tmp_path, workflows)

    def refuse(repo: str, number: int, body: str) -> None:
        raise GitHubError("GitHub says no.")

    monkeypatch.setattr(github, "post_comment", refuse)
    finished(client, run["id"])
    wait_until(lambda: len(push_sender.sent) >= 1)
    before = len(push_sender.sent)

    retry(client, run["id"], approved=approved_text("issue 1"))
    assert finished(client, run["id"])["state"] == "failed"

    wait_until(lambda: len(push_sender.sent) > before)


def failed_before_an_attempt(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    file_limits: str,
) -> tuple[dict, dict]:
    """A Project and its Run, whose second step, held to `file_limits`, failed before it had an
    Attempt: Parallel Sessions went off during the first. They are on again.
    """
    project = switched_on(client, git, tmp_path)
    text = BUILD_THEN_BUILD + f"    limits: {file_limits}\n"
    write_workflow(workflows, "two", text.replace("{projects}", project["name"]))
    task = make_task(client, project["id"])
    gate = script(claude, tmp_path, held=True)
    run = dispatched(client, task["id"], "two")
    wait_until_called(claude)
    updated(client, project["id"], parallel_sessions=False)
    gate.touch()
    done = finished(client, run["id"])
    step = done["steps"][1]
    assert (step["failure_reason"], step["attempts"]) == ("parallel_sessions_off", [])
    updated(client, project["id"], parallel_sessions=True)
    return project, done


FILE_LIMITS = "{minutes: 90, usd: 1.5, turns: 7}"


@pytest.mark.parametrize(
    ("file_limits", "sent", "expected"),
    [
        (FILE_LIMITS, {}, {"minutes": 90, "usd": 1.5, "turns": 7}),
        (FILE_LIMITS, {"usd": 9.5}, {"minutes": 90, "usd": 9.5, "turns": 7}),
        ("{turns: 7}", {}, {"minutes": 30, "usd": 5.0, "turns": 7}),
    ],
    ids=["the-files", "one-sent-over-the-files", "defaults-for-those-the-file-lacks"],
)
def test_retry_of_a_step_that_never_had_an_attempt_runs_under_the_files_limits(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    file_limits: str,
    sent: dict,
    expected: dict,
) -> None:
    _, done = failed_before_an_attempt(client, git, tmp_path, workflows, claude, file_limits)

    response = retry(client, done["id"], limits=sent)

    assert response.status_code == 200, response.text
    [attempt] = response.json()["steps"][1]["attempts"]
    assert attempt["limits"] == expected
    finished(client, done["id"])


def test_a_queued_retry_of_a_step_that_never_had_an_attempt_keeps_the_files_limits(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, done = failed_before_an_attempt(client, git, tmp_path, workflows, claude, FILE_LIMITS)
    write_workflow(workflows, "build", BUILD, projects=project["name"])
    other = make_task(client, project["id"], "Holds the cap")
    second = tmp_path / "second"  # for a gate file that is not there yet
    second.mkdir()
    gate = script(claude, second, held=True)
    holding = dispatched(client, other["id"], "build")
    wait_until_called(claude, 2)

    queued = retry(client, done["id"], limits={"usd": 9.5}).json()

    assert (queued["state"], queued["queued_for"]) == ("queued", "cap")
    assert queued["steps"][1]["attempts"] == []
    gate.touch()
    finished(client, holding["id"])
    [attempt] = finished(client, done["id"])["steps"][1]["attempts"]
    assert attempt["limits"] == {"minutes": 90, "usd": 9.5, "turns": 7}


def test_retry_of_a_step_with_an_attempt_keeps_its_limits_over_the_files(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    text = FAILS_ON.replace(
        "    changes_files", f"    limits: {{{FILE_LIMITS}}}\n    changes_files"
    )
    write_workflow(workflows, "triage", text, projects="mine")
    task = make_task(client, project["id"])
    succeeds(claude)
    done = finished(client, dispatched(client, task["id"], "triage")["id"])
    raised = retry(client, done["id"], limits={"usd": 9.5})
    assert raised.status_code == 200, raised.text
    finished(client, done["id"])

    again = retry(client, done["id"]).json()

    assert again["steps"][0]["attempts"][2]["limits"] == {"minutes": 90, "usd": 9.5, "turns": 7}
    finished(client, done["id"])


def issue_text(client: TestClient, run_id: int) -> Response:
    return client.get(f"/api/runs/{run_id}/text")


def failed_linked_run(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> dict:
    task = linked_task(client, github, tmp_path)
    write_workflow(workflows, "triage", FAILS_ON_LINKED, projects="alpha")
    succeeds(claude)
    run = dispatched(client, task["id"], "triage", approved_text("issue 1"))
    return finished(client, run["id"])


@pytest.mark.parametrize(
    "file_text",
    [
        None,  # removed
        "not: [valid",
        FAILS_ON_LINKED.replace("{projects}", "other").replace("{{", "{").replace("}}", "}"),
        # Unusable on the Task: it changes files and Parallel Sessions are off.
        CHANGES_FILES.replace("{projects}", "alpha"),
    ],
    ids=["removed", "invalid", "names-another-project", "unusable"],
)
def test_the_issue_text_to_retry_with_is_read_whatever_became_of_the_workflow_file(
    client: TestClient,
    github: FakeGitHub,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    file_text: str | None,
) -> None:
    run = failed_linked_run(client, github, tmp_path, workflows, claude)
    file = workflows / "triage.yaml"
    if file_text is None:
        file.unlink()
    else:
        file.write_text(file_text)
    github.edit_issue(REPO, 1, title="As it is now", body="Changed after the failure")
    github.comment(REPO, 1, "Seen it too.", author="hubot")
    github.comment(REPO, 1, "Spam", hidden=True)

    response = issue_text(client, run["id"])

    assert response.status_code == 200, response.text
    assert response.json() == approved_text(
        "As it is now",
        "Changed after the failure",
        [{"author": "hubot", "text": "Seen it too."}],
    )
    retried = retry(client, run["id"], approved=response.json())
    assert retried.status_code == 200, retried.text
    assert retried.json()["state"] == "running"
    finished(client, run["id"])


def test_a_retry_with_text_read_before_the_issue_changed_is_refused(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = failed_linked_run(client, github, tmp_path, workflows, claude)
    shown = issue_text(client, run["id"]).json()
    github.comment(REPO, 1, "One more thing.")

    response = retry(client, run["id"], approved=shown)

    assert (response.status_code, response.json()["reason"]) == (409, "issue_changed")


def test_the_issue_text_is_refused_where_it_cannot_be_read_and_says_why(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = failed_linked_run(client, github, tmp_path, workflows, claude)

    def refusal() -> tuple[int, str]:
        response = issue_text(client, run["id"])
        return response.status_code, response.json()["reason"]

    github.failure = "GitHub says no."
    assert refusal() == (502, "github_unreadable")
    github.failure = None
    github.close_issue(REPO, 1)
    assert refusal() == (409, "issue_not_open")
    github.reopen_issue(REPO, 1)
    project_id = client.get("/api/desk").json()["needs_you"][0]["project_id"]
    cleared = client.patch(f"/api/projects/{project_id}", json={"github_repo": None})
    assert cleared.status_code == 200, cleared.text  # which unlinks its Tasks
    assert refusal() == (409, "task_changed")


def test_the_text_to_retry_a_local_task_with_is_its_own_and_an_unknown_run_has_none(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)

    local = issue_text(client, done["id"])
    unknown = issue_text(client, done["id"] + 1)

    assert local.status_code == 200
    assert local.json()["comments"] == [] and local.json()["notes"] == []
    assert (unknown.status_code, unknown.json()["reason"]) == (404, "run_not_found")


def test_retry_of_a_claude_code_step_refuses_tokens(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)

    response = retry(client, done["id"], limits={"tokens": 1000})

    assert response.status_code == 422, response.text
    assert response.json()["reason"] == "limit_not_taken"
    assert "Claude Code takes no `tokens` limit" in response.json()["message"]
    assert get_run(client, done["id"])["state"] == "failed"


def test_a_step_changed_while_the_retry_waited_for_the_lock_is_decided_as_it_is_now(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    done = failed_run(client, tmp_path, workflows, claude)
    take_the_lock = runs_module.lock_out_other_changes

    def another_change_first(db: Session) -> None:
        with Session(client.app.state.engine) as other:  # a change made while this one waited
            step = other.get(Step, done["steps"][0]["id"])
            step.state = "cancelled"
            other.add(step)
            other.commit()
        take_the_lock(db)

    monkeypatch.setattr(runs_module, "lock_out_other_changes", another_change_first)

    response = retry(client, done["id"])

    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "run_not_retryable"
