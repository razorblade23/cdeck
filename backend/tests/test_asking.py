"""An Agent step that declares `ask`: the Run is Asking until your Answer runs the Step again
(ADR-0021).
"""

import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from intake_helpers import sync_and_take_on
from run_helpers import (
    GOOD_OUTPUT,
    TRIAGE,
    TRIAGE_LOCAL,
    approved_text,
    attempt_directory,
    dispatch,
    dispatched,
    finished,
    get_run,
    retry_run,
)
from test_post_step_checks import accept, run_with_change
from test_projects import make_project
from test_run_notifications import sent
from test_start import started
from test_sync import REPO, make_synced_project
from test_tasks import board, make_task
from test_web_push import register
from workflow_helpers import write_workflow
from worktree_helpers import switched_on, updated

from cdeck.workflows import runs as workflow_runs
from cdeck.workflows.runs import Runs

ASK = """\
    ask: {{ when: {{ outcome: [needs_info] }}, questions: comment }}
  - id: tell
    type: notify
    message: "{{{{ triage.outcome }}}}: {{{{ triage.comment }}}}"
"""
# The triage step, asking when it needs information, and a Step that reads what it returned.
ASKS = TRIAGE_LOCAL + ASK

SETTLED = {"outcome": "ready_for_agent", "comment": "The brief."}


def returns(claude: Path, output: dict) -> None:
    """What the stand-in Agent returns from here on."""
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(output)])


def asking_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, text: str = ASKS
) -> tuple[dict, dict, dict]:
    """A Project, a Task and a Run of the Workflow that is Asking."""
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", text, projects="mine")
    task = make_task(client, project["id"], "Fix the thing")
    returns(claude, GOOD_OUTPUT)
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    return project, task, run


def test_a_step_whose_output_matches_ask_leaves_the_run_asking_with_its_questions(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = asking_run(client, tmp_path, workflows, claude)

    assert run["state"] == "asking"
    assert run["finished_at"] is None
    [step] = run["steps"]  # the Step after it has not been reached
    assert (step["key"], step["state"], step["output"]) == ("triage", "waiting", GOOD_OUTPUT)
    [attempt] = step["attempts"]
    assert (attempt["state"], attempt["questions"], attempt["answer"]) == (
        "succeeded",
        "What version?",
        None,
    )
    assert run["asking"] == {
        "step_key": "triage",
        "attempt_id": attempt["id"],
        "questions": "What version?",
        "carry_on_fails": False,
    }
    assert client.get(f"/api/tasks/{task['id']}").json()["has_unfinished_run"] is True


def answer(client: TestClient, run: dict, text: str, attempt_id: int | None = None):
    """Answer the questions the Run is shown as Asking, or those of the Attempt given."""
    if attempt_id is None:
        attempt_id = run["asking"]["attempt_id"]
    body = {"attempt_id": attempt_id, "choice": "answer", "text": text}
    return client.post(f"/api/runs/{run['id']}/asking", json=body)


def answered(client: TestClient, run: dict, text: str) -> dict:
    """The Run once the Step, run again with this Answer, has ended."""
    response = answer(client, run, text)
    assert response.status_code == 200, response.text
    return finished(client, run["id"])


def test_answering_runs_the_same_step_again_and_later_steps_read_the_new_output(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, SETTLED)

    done = answered(client, run, "  Version 2.\nOn Linux. ")

    assert (done["state"], done["asking"]) == ("completed", None)
    triage, tell = done["steps"]
    assert (triage["key"], triage["state"], triage["output"]) == ("triage", "succeeded", SETTLED)
    first, second = triage["attempts"]
    assert (first["questions"], first["answer"]) == ("What version?", "Version 2.\nOn Linux.")
    assert (second["number"], second["state"], second["questions"]) == (2, "succeeded", None)
    assert second["conversation_id"] != first["conversation_id"]
    assert tell["state"] == "succeeded"
    assert sent(push_sender)[-1]["text"] == "ready_for_agent: The brief."


def test_the_next_attempts_prompt_opens_with_the_skill_and_holds_every_earlier_round(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, {"outcome": "needs_info", "comment": "Which system?"})
    again = answered(client, run, "Version 2.")

    assert (again["state"], again["asking"]["questions"]) == ("asking", "Which system?")
    returns(claude, {"outcome": "needs_info", "comment": "Which shell?"})
    third = answered(client, again, "Linux.")

    assert (third["state"], third["asking"]["questions"]) == ("asking", "Which shell?")
    first, second, last = [call["stdin"] for call in stand_in_claude.calls(claude)]
    assert last.startswith('/mattpocock-skills:triage Triage "Fix the thing".')
    assert second.startswith(first)  # the rendered prompt, then the rounds
    assert "What version?" not in first
    positions = [last.index(t) for t in ("What version?", "Version 2.", "Which system?", "Linux.")]
    assert positions == sorted(positions)
    assert "Which shell?" not in last
    assert [a["number"] for a in third["steps"][0]["attempts"]] == [1, 2, 3]


def test_the_attempt_an_answer_begins_has_the_limits_of_the_file(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = ASKS.replace("ask:", "limits: {{ usd: 2.5 }}\n    ask:")
    _, _, run = asking_run(client, tmp_path, workflows, claude, text)
    returns(claude, SETTLED)

    done = answered(client, run, "Version 2.")

    attempts = done["steps"][0]["attempts"]
    assert [a["limits"] for a in attempts] == [{"minutes": 30, "usd": 2.5, "turns": None}] * 2


def test_the_answer_is_final_and_a_stale_press_does_not_answer_a_later_round(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    first_round = run["asking"]["attempt_id"]
    returns(claude, {"outcome": "needs_info", "comment": "Which system?"})
    assert answer(client, run, "Version 2.").status_code == 200

    while_running = answer(client, run, "Version 3.")
    again = finished(client, run["id"])
    stale = answer(client, run, "Version 3.", first_round)

    assert (while_running.status_code, while_running.json()["reason"]) == (409, "run_not_asking")
    assert (stale.status_code, stale.json()["reason"]) == (409, "questions_superseded")
    assert get_run(client, run["id"])["asking"] == again["asking"]
    assert get_run(client, run["id"])["steps"][0]["attempts"][0]["answer"] == "Version 2."
    assert len(stand_in_claude.calls(claude)) == 2


def test_an_answer_holds_from_1_to_10000_characters(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)

    for text in ("", "   \n ", "a" * 10_001):
        assert answer(client, run, text).status_code == 422, repr(text[:10])
    assert get_run(client, run["id"])["state"] == "asking"

    returns(claude, SETTLED)
    done = answered(client, run, "a" * 10_000)
    assert done["steps"][0]["attempts"][0]["answer"] == "a" * 10_000


def test_only_an_asking_run_can_be_answered(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", ASKS, projects="mine")
    task = make_task(client, project["id"])
    returns(claude, SETTLED)
    done = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert answer(client, {"id": 999}, "x", 1).status_code == 404
    refused = answer(client, done, "x", done["steps"][0]["attempts"][0]["id"])
    assert (refused.status_code, refused.json()["reason"]) == (409, "run_not_asking")


def test_an_answered_step_waits_its_turn_like_any_agent_step(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    session_host: FakeSessionHost,
) -> None:
    _, task, run = asking_run(client, tmp_path, workflows, claude)
    started(client, task["id"])
    returns(claude, SETTLED)

    queued = answer(client, run, "Version 2.").json()

    assert (queued["state"], queued["queued_for"]) == ("queued", "session")
    assert queued["asking"] is None
    assert len(queued["steps"][0]["attempts"]) == 1
    session_host.end(task["id"])
    done = finished(client, run["id"])
    assert done["state"] == "completed"
    assert "Version 2." in stand_in_claude.calls(claude)[-1]["stdin"]


def test_an_asking_run_says_if_the_issue_changed_and_that_does_not_block_the_answer(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    github.open_issue(REPO, 1, "issue 1", "the body")
    project = make_synced_project(client, tmp_path, "mine")
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    write_workflow(workflows, "triage", TRIAGE + ASK, projects="mine")
    returns(claude, GOOD_OUTPUT)
    run = dispatched(client, task["id"], "triage", approved_text("issue 1", "the body"))
    run = finished(client, run["id"])
    url = f"/api/runs/{run['id']}/text-change"
    assert client.get(url).json() == {"changed": False}

    github.comment(REPO, 1, "Version 3, by the way.")

    assert client.get(url).json() == {"changed": True}
    returns(claude, SETTLED)
    assert answered(client, run, "Version 2.")["state"] == "completed"


def test_nothing_is_written_to_github_because_a_step_asked(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    github.open_issue(REPO, 1, "issue 1", "the body")
    project = make_synced_project(client, tmp_path, "mine")
    sync_and_take_on(client, project["id"])
    [task] = board(client, project["id"])["later"]
    write_workflow(workflows, "triage", TRIAGE + ASK, projects="mine")
    returns(claude, GOOD_OUTPUT)
    run = dispatched(client, task["id"], "triage", approved_text("issue 1", "the body"))
    run = finished(client, run["id"])
    github.edit_issue(REPO, 1, body="rewritten meanwhile")
    returns(claude, SETTLED)

    done = answered(client, run, "Version 2.")

    assert done["state"] == "completed"
    assert github.writes == []
    # The Run keeps the Issue as it was approved: answering is not a new reading of it.
    assert "the body" in stand_in_claude.calls(claude)[-1]["stdin"]
    assert "rewritten" not in stand_in_claude.calls(claude)[-1]["stdin"]


def test_a_failure_wins_over_a_question(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = ASKS.replace("ask:", "fails_on: {{ outcome: [needs_info] }}\n    ask:")

    _, _, run = asking_run(client, tmp_path, workflows, claude, text)

    assert (run["state"], run["asking"]) == ("failed", None)
    assert run["steps"][0]["failure_reason"] == "fails_on"
    assert run["steps"][0]["attempts"][0]["questions"] is None


def test_an_output_that_does_not_match_the_schema_fails_rather_than_asks(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", ASKS, projects="mine")
    task = make_task(client, project["id"])
    returns(claude, {"outcome": "needs_info"})  # no `comment`

    run = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert (run["state"], run["asking"]) == ("failed", None)
    assert run["steps"][0]["failure_reason"] == "output_not_matching_schema"


def test_an_asking_run_is_the_tasks_unfinished_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task, run = asking_run(client, tmp_path, workflows, claude)

    second = dispatch(client, task["id"], "triage")
    archive = client.post(f"/api/projects/{project['id']}/archive")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    change = client.patch(f"/api/projects/{project['id']}", json={"working_dir": str(elsewhere)})

    assert (second.status_code, second.json()["reason"]) == (409, "run_unfinished")
    assert (archive.status_code, archive.json()["reason"]) == (409, "project_has_run")
    assert (change.status_code, change.json()["reason"]) == (409, "project_has_run")
    [summary] = client.get(f"/api/projects/{project['id']}/run-summaries").json()
    assert (summary["task_id"], summary["state"]) == (task["id"], "asking")
    [listed_run] = client.get(f"/api/projects/{project['id']}/runs").json()
    assert (listed_run["run_id"], listed_run["state"]) == (run["id"], "asking")
    attempt_id = run["steps"][0]["attempts"][0]["id"]
    resumed = client.post(f"/api/runs/{run['id']}/attempts/{attempt_id}/resume", json={})
    assert (resumed.status_code, resumed.json()["reason"]) == (409, "run_unfinished")


def test_an_asking_run_can_be_cancelled_and_then_not_answered(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)

    cancelled = client.post(f"/api/runs/{run['id']}/cancel").json()

    assert (cancelled["state"], cancelled["asking"]) == ("cancelled", None)
    assert [s["state"] for s in cancelled["steps"]] == ["cancelled"]
    refused = answer(client, run, "Too late")
    assert (refused.status_code, refused.json()["reason"]) == (409, "run_not_asking")


def test_a_task_reaching_done_cancels_its_asking_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = asking_run(client, tmp_path, workflows, claude)

    moved(client, task["id"], "done")

    after = get_run(client, run["id"])
    assert (after["state"], after["cancelled_by"]) == ("cancelled", "task_done")


def test_deleting_a_task_removes_its_asking_run_and_its_rounds(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, {"outcome": "needs_info", "comment": "Which system?"})
    answered(client, run, "Version 2.")

    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204

    assert client.get(f"/api/runs/{run['id']}").status_code == 404


def test_an_asking_run_survives_a_restart_and_is_answered_through_a_fresh_runs(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    state = client.app.state
    state.runs = Runs(
        state.engine, state.step_adapter, state.git, lambda: None, read_paths=state.read_paths
    )
    state.runs.look()  # what the observer does when cdeck is back up
    assert get_run(client, run["id"])["asking"] == run["asking"]
    returns(claude, SETTLED)

    done = answered(client, run, "Version 2.")

    assert done["state"] == "completed"


def test_a_step_that_changes_files_can_ask_and_runs_again_in_the_tasks_worktree(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    changing = ASKS.replace("    changes_files: false\n", "")
    write_workflow(workflows, "triage", changing, projects=project["name"])
    task = make_task(client, project["id"], "Fix the thing")
    returns(claude, GOOD_OUTPUT)
    run = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert (run["state"], run["reached_file_changing_step"]) == ("asking", True)
    returns(claude, SETTLED)

    done = answered(client, run, "Version 2.")

    assert done["state"] == "completed"
    first, second = stand_in_claude.calls(claude)
    assert second["cwd"] == first["cwd"]


def test_an_output_that_does_not_match_ask_carries_the_run_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", ASKS, projects="mine")
    task = make_task(client, project["id"])
    returns(claude, SETTLED)

    run = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert (run["state"], run["asking"]) == ("completed", None)
    assert run["steps"][0]["attempts"][0]["questions"] is None


def reply(
    client: TestClient,
    run: dict,
    choice: str,
    text: str | None = None,
    attempt_id: int | None = None,
):
    """Make one of the choices about the questions the Run is shown as Asking."""
    if attempt_id is None:
        attempt_id = run["asking"]["attempt_id"]
    body = {"attempt_id": attempt_id, "choice": choice}
    if text is not None:
        body["text"] = text
    return client.post(f"/api/runs/{run['id']}/asking", json=body)


def test_go_with_recommended_answers_in_one_press_and_runs_the_step_again(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, SETTLED)

    response = reply(client, run, "recommended")

    assert response.status_code == 200, response.text
    done = finished(client, run["id"])
    assert done["state"] == "completed"
    first, second = done["steps"][0]["attempts"]
    assert first["answer"] == "Go with recommended"
    assert second["number"] == 2
    assert "they answered:\nGo with recommended" in stand_in_claude.calls(claude)[-1]["stdin"]


def test_what_you_typed_follows_go_with_recommended(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, SETTLED)

    assert reply(client, run, "recommended", "  But not on Windows.\n").status_code == 200

    done = finished(client, run["id"])
    sent_text = "Go with recommended\n\nBut not on Windows."
    assert done["steps"][0]["attempts"][0]["answer"] == sent_text
    assert sent_text in stand_in_claude.calls(claude)[-1]["stdin"]


def test_go_with_recommended_and_what_follows_it_hold_10000_characters_together(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    room = 10_000 - len("Go with recommended\n\n")

    assert reply(client, run, "recommended", "a" * (room + 1)).status_code == 422
    assert get_run(client, run["id"])["state"] == "asking"

    returns(claude, SETTLED)
    assert reply(client, run, "recommended", "a" * room).status_code == 200
    done = finished(client, run["id"])
    assert len(done["steps"][0]["attempts"][0]["answer"]) == 10_000


def test_carrying_on_without_answering_lets_the_step_succeed_as_it_stands(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    _, _, run = asking_run(client, tmp_path, workflows, claude)

    response = reply(client, run, "carry_on")

    assert response.status_code == 200, response.text
    done = response.json()
    assert (done["state"], done["asking"]) == ("completed", None)
    triage, tell = done["steps"]
    assert (triage["state"], triage["output"]) == ("succeeded", GOOD_OUTPUT)
    assert triage["finished_at"] is not None
    [attempt] = triage["attempts"]  # no Attempt is added
    assert (attempt["questions"], attempt["answer"]) == ("What version?", None)
    assert tell["state"] == "succeeded"
    assert sent(push_sender)[-1]["text"] == "needs_info: What version?"
    assert len(stand_in_claude.calls(claude)) == 1


@pytest.mark.parametrize("choice", ["recommended", "carry_on"])
def test_a_stale_press_does_not_reach_a_later_round(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, choice: str
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    first_round = run["asking"]["attempt_id"]
    returns(claude, {"outcome": "needs_info", "comment": "Which system?"})
    again = answered(client, run, "Version 2.")

    stale = reply(client, run, choice, attempt_id=first_round)

    assert (stale.status_code, stale.json()["reason"]) == (409, "questions_superseded")
    assert get_run(client, run["id"]) == again
    assert len(stand_in_claude.calls(claude)) == 2


@pytest.mark.parametrize("choice", ["recommended", "carry_on"])
def test_the_choice_is_final_and_is_refused_unless_the_run_is_asking(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, choice: str
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, SETTLED)
    assert reply(client, run, choice).status_code == 200
    done = finished(client, run["id"])

    for second in ("recommended", "carry_on"):
        refused = reply(client, run, second)
        assert (refused.status_code, refused.json()["reason"]) == (409, "run_not_asking")
    assert get_run(client, run["id"]) == done


def test_only_an_answer_needs_text_of_its_own(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)

    assert reply(client, run, "answer").status_code == 422
    assert get_run(client, run["id"])["state"] == "asking"

    # Carrying on sends nothing, so whatever text comes with it is not an Answer.
    carried = reply(client, run, "carry_on", "a" * 10_001)
    assert carried.status_code == 200, carried.text
    assert carried.json()["steps"][0]["attempts"][0]["answer"] is None


# The asking step, but one that may change files, so that its branches and tags are checked.
CHANGING_ASKS = ASKS.replace("    changes_files: false\n", "")


def test_accepting_a_step_whose_output_also_matches_ask_leaves_the_run_asking(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    project = switched_on(client, git, tmp_path)
    write_workflow(workflows, "triage", CHANGING_ASKS, projects=project["name"])
    task = make_task(client, project["id"], "Fix the thing")
    failed = run_with_change(
        client,
        "triage",
        task,
        claude,
        tmp_path,
        lambda: git.make_tag(tmp_path / "repository", "v1"),
    )
    assert (failed["state"], failed["asking"]) == ("failed", None)
    assert failed["steps"][0]["failure_reason"] == "refs_changed"

    run = accept(client, failed["id"]).json()

    assert (run["state"], run["finished_at"]) == ("asking", None)
    assert [n["event"] for n in sent(push_sender, 2)] == ["failed", "asking"]
    [step] = run["steps"]  # the Step after it has not been reached
    assert (step["state"], step["accepted"], step["finished_at"]) == ("waiting", True, None)
    assert (step["failure_reason"], step["output"]) == (None, GOOD_OUTPUT)
    [attempt] = step["attempts"]
    assert (attempt["state"], attempt["questions"]) == ("succeeded", "What version?")
    assert run["asking"] == {
        "step_key": "triage",
        "attempt_id": attempt["id"],
        "questions": "What version?",
        "carry_on_fails": False,
    }

    returns(claude, SETTLED)
    done = answered(client, run, "Version 2.")

    assert done["state"] == "completed"
    triage = done["steps"][0]
    # What was accepted was the earlier Attempt's changes, not what the Step gives now.
    assert (triage["accepted"], triage["ref_changes"]) == (False, None)
    assert "Version 2." in stand_in_claude.calls(claude)[-1]["stdin"]


def test_carrying_on_after_an_accept_leaves_the_step_accepted(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = switched_on(client, git, tmp_path)
    write_workflow(workflows, "triage", CHANGING_ASKS, projects=project["name"])
    task = make_task(client, project["id"], "Fix the thing")
    failed = run_with_change(
        client,
        "triage",
        task,
        claude,
        tmp_path,
        lambda: git.make_tag(tmp_path / "repository", "v1"),
    )
    run = accept(client, failed["id"]).json()

    done = reply(client, run, "carry_on").json()

    assert done["state"] == "completed"
    triage = done["steps"][0]
    assert (triage["state"], triage["accepted"], triage["output"]) == (
        "succeeded",
        True,
        GOOD_OUTPUT,
    )
    assert triage["ref_changes"][0]["ref"] == "refs/tags/v1"


def retried(client: TestClient, run: dict, **limits) -> dict:
    """The Run once the Step it failed at, Retried, has ended or asks."""
    response = retry_run(client, run["id"], {"limits": limits})
    assert response.status_code == 200, response.text
    return finished(client, run["id"])


def fails(claude: Path) -> None:
    """The stand-in Agent reports an error from here on."""
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(None, is_error=True)]
    )


def test_a_retry_after_an_answer_keeps_every_earlier_round(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, _, run = asking_run(client, tmp_path, workflows, claude)
    returns(claude, {"outcome": "needs_info", "comment": "Which system?"})
    again = answered(client, run, "Version 2.")
    fails(claude)
    failed = answered(client, again, "Linux.")
    assert failed["state"] == "failed"
    returns(claude, SETTLED)

    done = retried(client, failed)

    assert done["state"] == "completed"
    *_, before, prompt = [call["stdin"] for call in stand_in_claude.calls(claude)]
    assert prompt == before  # that of the Attempt that failed
    rounds = ("What version?", "Version 2.", "Which system?", "Linux.")
    positions = [prompt.index(text) for text in rounds]
    assert positions == sorted(positions)
    answers = [a["answer"] for a in done["steps"][0]["attempts"]]
    assert answers == ["Version 2.", "Linux.", None, None]


@pytest.mark.parametrize(
    ("raised", "expected_usd"), [({}, 2.5), ({"usd": 4}, 4)], ids=["file", "raised"]
)
def test_a_retry_of_an_answered_step_whose_attempt_never_began_has_the_files_limits(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    raised: dict,
    expected_usd: float,
) -> None:
    project = switched_on(client, git, tmp_path)
    text = CHANGING_ASKS.replace("ask:", "limits: {{ usd: 2.5 }}\n    ask:")
    write_workflow(workflows, "triage", text, projects=project["name"])
    task = make_task(client, project["id"], "Fix the thing")
    fails(claude)
    failed = finished(client, dispatched(client, task["id"], "triage")["id"])
    returns(claude, GOOD_OUTPUT)
    run = retried(client, failed, usd=9)  # the Attempt that asks has more than the file gives
    assert run["asking"] is not None
    updated(client, project["id"], parallel_sessions=False)
    refused = answered(client, run, "Version 2.")  # no Attempt can begin
    assert refused["steps"][0]["failure_reason"] == "parallel_sessions_off"
    assert len(refused["steps"][0]["attempts"]) == 2
    updated(client, project["id"], parallel_sessions=True)
    returns(claude, SETTLED)

    done = retried(client, refused, **raised)

    assert done["state"] == "completed"
    last = done["steps"][0]["attempts"][-1]
    assert (last["number"], last["limits"]["usd"]) == (3, expected_usd)
    assert "Version 2." in stand_in_claude.calls(claude)[-1]["stdin"]


def test_a_look_that_read_the_run_as_asking_does_not_reach_the_next_step_after_an_answer(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Answer commits between what a look reads and its taking the write lock."""
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", ASKS, projects="mine")
    task = make_task(client, project["id"], "Fix the thing")
    returns(claude, GOOD_OUTPUT)
    run = dispatched(client, task["id"], "triage")
    deadline = time.monotonic() + 20
    while not (attempt_directory(run) / "outcome.json").exists():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    runs = client.app.state.runs
    look_at, lock = runs._look_at, workflow_runs.lock_out_other_changes
    replies = []

    def answer_then_lock(db) -> None:
        monkeypatch.setattr(workflow_runs, "lock_out_other_changes", lock)
        returns(claude, SETTLED)
        replies.append(answer(client, get_run(client, run["id"]), "Version 2."))
        lock(db)

    def made_asking_then_looked_at(run_id: int) -> bool:
        look_at(run_id)  # the Run is Asking from here on
        monkeypatch.setattr(workflow_runs, "lock_out_other_changes", answer_then_lock)
        return look_at(run_id)

    monkeypatch.setattr(runs, "_look_at", made_asking_then_looked_at)
    runs.look()

    [reply] = replies
    assert reply.status_code == 200, reply.text
    after = get_run(client, run["id"])
    assert [(s["key"], s["state"]) for s in after["steps"]] == [("triage", "running")]
