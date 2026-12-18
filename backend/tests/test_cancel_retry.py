"""Retry carries on a Cancelled Run from the Step where it ended (ADR-0015, ADR-0016)."""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import (
    TRIAGE,
    TRIAGE_LOCAL,
    approved_text,
    attempt_directory,
    dispatched,
    finished,
    get_run,
)
from sqlmodel import Session, select
from test_agent_step_runs import linked_task
from test_asking import SETTLED, asking_run, returns
from test_blocker_dropped import label, waiting
from test_delegate_steps import children_of
from test_failure_retry import failed_run, retry
from test_gate_steps import answer, at_a_gate
from test_issue_steps import issue_run
from test_projects import make_project
from test_run_cancelling import hanging_run, wait_for_supervisor_to_end
from test_run_notifications import sent
from test_start import started
from test_stopping_steps import Stopping, slow_to_stop
from test_sync import REPO
from test_sync_timer import wait_until
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.workflows.merge_steps import Stopped
from cdeck.workflows.models import Attempt, Run, Step
from cdeck.workflows.runs import _comment_marker, _Look, _RunEnded


def cancelled(client: TestClient, run: dict) -> dict:
    response = client.post(f"/api/runs/{run['id']}/cancel")
    assert response.status_code == 200, response.text
    return response.json()


def retried(client: TestClient, run: dict, **body) -> dict:
    response = retry(client, run["id"], **body)
    assert response.status_code == 200, response.text
    return response.json()


def stopped_run(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> tuple:
    """A Task and its Run, cancelled while its Agent step ran, whose step has stopped."""
    _, task, run = hanging_run(client, tmp_path, workflows, claude)
    wait_until(lambda: len(stand_in_claude.calls(claude)) == 1)
    run = cancelled(client, run)
    wait_for_supervisor_to_end(client)
    client.app.state.runs.look()
    returns(claude, SETTLED)
    return task, run


def test_retry_of_a_run_cancelled_while_its_agent_step_ran_begins_a_new_attempt(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = stopped_run(client, tmp_path, workflows, claude)

    again = retried(client, run, limits={"usd": 9})

    assert (again["state"], again["cancelled_by"], again["finished_at"]) == ("running", None, None)
    [step] = again["steps"]
    assert (step["state"], step["finished_at"]) == ("running", None)
    first, second = step["attempts"]
    assert (first["number"], first["state"]) == (1, "cancelled")
    assert (second["number"], second["state"]) == (2, "running")
    assert second["conversation_id"] != first["conversation_id"]
    assert second["limits"] == {**first["limits"], "usd": 9}
    assert finished(client, run["id"])["state"] == "completed"


def test_retry_while_the_cancelled_step_is_still_stopping_queues_the_run_until_it_has(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"])
    ready, release = slow_to_stop(claude, tmp_path)
    run = dispatched(client, task["id"], "triage")
    wait_until(ready.exists)
    pid = _supervisor_pid(client)
    stopping = Stopping(cancelled(client, run), release, pid)
    returns(claude, SETTLED)

    queued = retried(client, run)

    assert queued["state"] == "queued"
    client.app.state.runs.look()
    assert get_run(client, run["id"])["state"] == "queued"
    assert stopping.alive()
    stopping.stop()
    done = finished(client, run["id"])
    assert done["state"] == "completed"
    assert [a["number"] for a in done["steps"][0]["attempts"]] == [1, 2]


def _supervisor_pid(client: TestClient) -> int:
    with Session(client.app.state.engine) as db:
        [attempt] = db.exec(select(Attempt))
    assert attempt.supervisor_pid is not None
    return attempt.supervisor_pid


def test_retry_of_a_run_cancelled_while_queued_begins_attempt_1(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"])
    started(client, task["id"])
    returns(claude, SETTLED)
    queued = dispatched(client, task["id"], "triage")
    assert queued["state"] == "queued"
    run = cancelled(client, queued)
    session_host.end(task["id"])

    again = retried(client, run)

    [attempt] = again["steps"][0]["attempts"]
    assert attempt["number"] == 1
    assert finished(client, run["id"])["state"] == "completed"


def test_retry_of_a_run_cancelled_while_asking_runs_the_step_again_without_answering(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, {"outcome": "needs_info", "comment": "Which system?"})
    answered_once = client.post(
        f"/api/runs/{run['id']}/asking",
        json={
            "attempt_id": run["asking"]["attempt_id"],
            "choice": "answer",
            "text": "Version 2.",
        },
    )
    assert answered_once.status_code == 200, answered_once.text
    asking = finished(client, run["id"])
    assert asking["state"] == "asking"
    run = cancelled(client, asking)
    returns(claude, SETTLED)

    retried(client, run)
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    attempts = done["steps"][0]["attempts"]
    assert [(a["number"], a["questions"], a["answer"]) for a in attempts] == [
        (1, "What version?", "Version 2."),
        (2, "Which system?", None),
        (3, None, None),
    ]
    prompt = stand_in_claude.calls(claude)[-1]["stdin"]
    assert "Version 2." in prompt and "Which system?" not in prompt


def test_retry_of_a_run_cancelled_at_a_gate_asks_the_gate_again(
    client: TestClient, tmp_path: Path, workflows: Path, push_sender: FakePushSender
) -> None:
    _, task, run = at_a_gate(client, tmp_path, workflows)
    sent(push_sender)  # the one for reaching the Gate
    run = cancelled(client, run)

    again = retried(client, run)

    assert (again["state"], again["finished_at"]) == ("at_gate", None)
    assert [(s["key"], s["state"]) for s in again["steps"]] == [("ask", "waiting")]
    assert again["gate"]["step_key"] == "ask"
    messages = sent(push_sender, 3)  # the cancel settled the first
    assert messages[1]["event"] == "settled"
    assert (messages[2]["event"], messages[2]["run_id"], messages[2]["task_id"]) == (
        "gate",
        run["id"],
        task["id"],
    )
    done = answer(client, run["id"], "go")
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "completed"


def test_retry_of_a_run_cancelled_on_an_issue_step_carries_it_out_at_the_next_look(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = issue_run(client, github, tmp_path, workflows)
    run = cancelled(client, run)
    assert github.writes == []

    again = retried(client, run, approved=approved_text("issue 1"))

    assert (again["state"], again["steps"][0]["state"]) == ("running", "running")
    assert github.writes == []
    assert finished(client, run["id"])["state"] == "completed"
    assert [w[0] for w in github.writes].count("post_comment") == 1


def test_a_run_cancelled_by_its_task_going_to_done_is_retried_once_the_task_leaves_done(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = hanging_run(client, tmp_path, workflows, claude)
    moved(client, task["id"], "done")
    wait_for_supervisor_to_end(client)
    client.app.state.runs.look()

    refused = retry(client, run["id"])
    assert (refused.status_code, refused.json()["reason"]) == (409, "task_done")
    moved(client, task["id"], "now")
    again = retried(client, run)

    assert (again["state"], again["cancelled_by"]) == ("running", None)


def test_a_run_cancelled_by_something_else_is_retried(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = hanging_run(client, tmp_path, workflows, claude)
    # A `cancel` file nobody here wrote about, which the observer finds the outcome of.
    (attempt_directory(run) / "cancel").write_text("shutdown")
    run = finished(client, run["id"])
    assert (run["state"], run["cancelled_by"]) == ("cancelled", "other")
    wait_for_supervisor_to_end(client)

    again = retried(client, run)

    assert (again["state"], again["cancelled_by"]) == ("running", None)


def test_retry_of_a_cancelled_run_is_refused_while_the_task_has_another_unfinished_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task, run = stopped_run(client, tmp_path, workflows, claude)
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    dispatched(client, task["id"], "triage")

    response = retry(client, run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_unfinished")
    assert get_run(client, run["id"])["state"] == "cancelled"


def test_retry_of_a_cancelled_linked_run_is_an_approval_of_the_issue_as_it_is(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task = linked_task(client, github, tmp_path)
    write_workflow(workflows, "triage", TRIAGE, projects="alpha")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, task["id"], "triage", approved_text("issue 1", ""))
    run = cancelled(client, run)
    github.edit_issue(REPO, 1, body="Changed since")

    no_approval = retry(client, run["id"])
    stale = retry(client, run["id"], approved=approved_text("issue 1", ""))

    assert (no_approval.status_code, no_approval.json()["reason"]) == (422, "approval_required")
    assert (stale.status_code, stale.json()["reason"]) == (409, "issue_changed")
    assert get_run(client, run["id"])["state"] == "cancelled"


def test_retry_of_a_cancelled_run_is_refused_once_the_task_is_unlinked_from_its_issue(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    project, _, run = issue_run(client, github, tmp_path, workflows)
    run = cancelled(client, run)
    cleared = client.patch(f"/api/projects/{project['id']}", json={"github_repo": None})
    assert cleared.status_code == 200, cleared.text  # which unlinks its Tasks

    response = retry(client, run["id"], approved=approved_text("issue 1"))

    assert (response.status_code, response.json()["reason"]) == (409, "task_changed")


@pytest.mark.parametrize("state", ["queued", "running", "at_gate", "asking", "completed"])
def test_retry_refuses_a_run_that_has_neither_failed_nor_been_cancelled(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    state: str,
) -> None:
    if state == "queued":
        project = make_project(client, tmp_path, "mine")
        write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
        task = make_task(client, project["id"])
        started(client, task["id"])
        run = dispatched(client, task["id"], "triage")
    elif state == "running":
        *_, run = hanging_run(client, tmp_path, workflows, claude)
    elif state == "at_gate":
        *_, run = at_a_gate(client, tmp_path, workflows)
    elif state == "asking":
        *_, run = asking_run(client, tmp_path, workflows, claude)
    else:
        project = make_project(client, tmp_path, "mine")
        write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
        returns(claude, SETTLED)
        task = make_task(client, project["id"])
        run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert run["state"] == state

    response = retry(client, run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    assert "Failed or was Cancelled" in response.json()["message"]


def test_retry_of_a_run_cancelled_before_it_reached_a_step_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    _, _, blocker_id, run = waiting(client, tmp_path, workflows)
    label(client, blocker_id)
    to_done = {"column": "done", "position": 0, "runs_answered": [run["id"]]}
    assert client.post(f"/api/tasks/{blocker_id}/move", json=to_done).status_code == 200
    assert get_run(client, run["id"])["cancelled_by"] == "blocker_dropped"

    response = retry(client, run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")


def made_run(
    client: TestClient,
    tmp_path: Path,
    steps: list[tuple[dict, str]],
    state: str,
    cancelled_by: str | None = None,
    parent: bool = False,
    children: int = 0,
) -> int:
    """A Run, as the database could hold it, whose Steps are the definitions with their states."""
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    with Session(client.app.state.engine) as db:
        parent_id = None
        if parent:
            parent_run = Run(
                task_id=make_task(client, project["id"])["id"],
                workflow_id="w",
                workflow_name="w",
                workflow={"steps": []},
                task_title="parent",
                state="at_join",  # a Child Run is retried only with its Parent unfinished
            )
            db.add(parent_run)
            db.commit()
            parent_id = parent_run.id
        run = Run(
            task_id=task["id"],
            workflow_id="w",
            workflow_name="w",
            workflow={"steps": [definition for definition, _ in steps]},
            task_title=task["title"],
            state=state,
            cancelled_by=cancelled_by,
            parent_run_id=parent_id,
        )
        db.add(run)
        db.commit()
        for position, (definition, step_state) in enumerate(steps):
            db.add(
                Step(
                    run_id=run.id,
                    key=definition["id"],
                    position=position,
                    type=definition["type"],
                    state=step_state,
                    definition=definition,
                    output={"runs": []} if definition["type"] == "delegate" else None,
                )
            )
        db.commit()
        for _ in range(children):
            child_task = make_task(client, project["id"])
            db.add(
                Run(
                    task_id=child_task["id"],
                    workflow_id="w",
                    workflow_name="w",
                    workflow={"steps": []},
                    task_title="child",
                    state="cancelled",
                    cancelled_by="user",
                    parent_run_id=run.id,
                )
            )
        db.commit()
        return run.id


NOTIFY = {"id": "tell", "type": "notify", "message": "hi"}


def test_retry_of_a_parent_run_cancelled_after_beginning_child_runs_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    steps = [
        ({"id": "hand", "type": "delegate"}, "succeeded"),
        (NOTIFY, "cancelled"),  # a step between the Delegate step and the Join
    ]
    run_id = made_run(client, tmp_path, steps, "cancelled", "user", children=1)

    response = retry(client, run_id)

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    assert get_run(client, run_id)["state"] == "cancelled"


def test_a_parent_run_cancelled_after_its_join_is_retried_from_its_step_and_its_children_stay(
    client: TestClient, tmp_path: Path
) -> None:
    steps = [
        ({"id": "hand", "type": "delegate"}, "succeeded"),
        ({"id": "join", "type": "join", "delegate": "hand"}, "succeeded"),
        (NOTIFY, "cancelled"),
    ]
    run_id = made_run(client, tmp_path, steps, "cancelled", "user", children=2)
    children = [
        (c["state"], c["cancelled_by"]) for c in children_of(client, get_run(client, run_id))
    ]

    response = retry(client, run_id)

    assert response.status_code == 200, response.text
    after = get_run(client, run_id)
    assert after["state"] != "cancelled"
    assert [s["state"] for s in after["steps"]][:2] == ["succeeded", "succeeded"]
    assert after["steps"][2]["key"] == "tell" and after["steps"][2]["state"] != "cancelled"
    assert [(c["state"], c["cancelled_by"]) for c in children_of(client, after)] == children
    assert children == [("cancelled", "user")] * 2


def test_retry_of_a_parent_run_cancelled_at_a_join_whose_child_runs_are_gone_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    steps = [
        ({"id": "hand", "type": "delegate"}, "succeeded"),
        ({"id": "join", "type": "join", "delegate": "hand"}, "cancelled"),
    ]
    run_id = made_run(client, tmp_path, steps, "cancelled", "user")  # no Child Run is left

    response = retry(client, run_id)

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    assert get_run(client, run_id)["state"] == "cancelled"


def test_retry_of_a_cancelled_run_with_no_child_runs_still_works(
    client: TestClient, tmp_path: Path
) -> None:
    steps = [({"id": "hand", "type": "delegate"}, "succeeded"), (NOTIFY, "cancelled")]
    run_id = made_run(client, tmp_path, steps, "cancelled", "user")

    response = retry(client, run_id)

    assert response.status_code == 200, response.text


@pytest.mark.parametrize("by", ["user", "blocker_cancelled"])
def test_retry_of_a_cancelled_child_run_is_refused(
    client: TestClient, tmp_path: Path, by: str
) -> None:
    run_id = made_run(client, tmp_path, [(NOTIFY, "cancelled")], "cancelled", by, parent=True)

    response = retry(client, run_id)

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")


def test_retry_of_a_failed_child_run_still_works(client: TestClient, tmp_path: Path) -> None:
    run_id = made_run(client, tmp_path, [(NOTIFY, "failed")], "failed", parent=True)

    response = retry(client, run_id)

    assert response.status_code == 200, response.text


def test_an_older_cancelled_run_is_not_retried_but_the_latest_one_is(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task, older = stopped_run(client, tmp_path, workflows, claude)
    assert get_run(client, older["id"])["superseded"] is False
    newer = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert newer["state"] == "completed"

    response = retry(client, older["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    assert "later Run" in response.json()["message"]
    assert get_run(client, older["id"])["superseded"] is True
    assert get_run(client, newer["id"])["superseded"] is False


def test_an_older_failed_run_is_not_retried_but_the_latest_one_is(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    older = failed_run(client, tmp_path, workflows, claude)
    returns(claude, SETTLED)
    newer = finished(client, dispatched(client, older["task_id"], "triage")["id"])
    assert newer["state"] == "completed"
    before = get_run(client, older["id"])

    response = retry(client, older["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    assert "later Run" in response.json()["message"]
    assert get_run(client, older["id"])["state"] == "failed"
    assert get_run(client, older["id"])["steps"] == before["steps"]
    assert get_run(client, older["id"])["superseded"] is True
    assert get_run(client, newer["id"])["superseded"] is False


def _look_of(client: TestClient, run_id: int, key: str) -> _Look:
    """The token a look at the Step takes when it begins."""
    with Session(client.app.state.engine) as db:
        [step] = db.exec(select(Step).where(Step.run_id == run_id, Step.key == key))
    return _Look(step.id, step.started_at)


def test_an_issue_look_begun_before_the_cancel_posts_nothing_once_the_run_is_retried(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = issue_run(client, github, tmp_path, workflows)
    key = run["steps"][0]["key"]
    stale = _look_of(client, run["id"], key)  # the look began here ...
    run = cancelled(client, run)
    retried(
        client, run, approved=approved_text("issue 1")
    )  # ... and the Retry came before its write
    runs = client.app.state.runs
    with Session(client.app.state.engine) as db:
        marker = _comment_marker(db.get(Run, run["id"]), key)

    with pytest.raises(_RunEnded):
        runs._comment_on_issue(REPO, 1, run["id"], key, "late", marker, stale)

    assert github.writes == []
    assert finished(client, run["id"])["state"] == "completed"
    assert [w[0] for w in github.writes].count("post_comment") == 1


def test_a_merge_look_begun_before_the_cancel_stops_once_the_step_is_retried(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, _, run = issue_run(client, github, tmp_path, workflows)
    key = run["steps"][0]["key"]
    runs = client.app.state.runs
    stale = _look_of(client, run["id"], key)
    assert not isinstance(runs._merge_stands(run["id"], stale), Stopped)  # nothing changed yet
    run = cancelled(client, run)
    retried(client, run, approved=approved_text("issue 1"))

    assert isinstance(runs._merge_stands(run["id"], stale), Stopped)
    assert not isinstance(runs._merge_stands(run["id"], _look_of(client, run["id"], key)), Stopped)


def test_a_task_step_look_begun_before_the_cancel_writes_nothing_once_the_run_is_retried(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"], "Old title")
    write_workflow(
        workflows,
        "record",
        "version: 1\nprojects: [mine]\nsteps:\n"
        "  - id: record\n    type: task\n    note: 'Looked at {{ task.title }}.'\n",
    )
    run = dispatched(client, task["id"], "record")
    assert run["steps"][0]["state"] == "running"  # not yet carried out: no look has been made
    runs = client.app.state.runs
    with Session(client.app.state.engine) as old:  # the look begins here, with the old text
        old_run = old.get(Run, run["id"])
        [old_step] = old.exec(select(Step).where(Step.run_id == run["id"]))
        run = cancelled(client, run)
        client.patch(f"/api/tasks/{task['id']}", json={"title": "New title"})
        retried(client, run)  # the Retry begins the Step again

        assert runs._carry_out_task_step(old, old_run, old_step) is False  # stale: it drops out

    assert client.get(f"/api/tasks/{task['id']}/notes").json() == []
    assert finished(client, run["id"])["state"] == "completed"
    [note] = client.get(f"/api/tasks/{task['id']}/notes").json()
    assert note["text"] == "Looked at New title."
