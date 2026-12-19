"""A Join step: the Run waits At a Join until every Child Run of a Delegate step is Completed or
Cancelled, then goes on with `outcome` and `summaries` (ADR-0024).
"""

import json
import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import approved_text, dispatch, get_run, retry_run, wait_for_calls
from test_creating_task_validation import CREATE, GATE, HEAD, PLAN
from test_delegate_steps import (
    CHILD,
    SUMMARY,
    children_commit,  # noqa: F401  (an autouse fixture)
    children_of,
    delegating,
    hang,
)
from test_delegate_validation import DELEGATE, entry_of
from test_gate_steps import answer
from test_run_cancelling import wait_for_supervisor_to_end
from test_web_push import register
from workflow_helpers import write_workflow

JOIN = """\
  - id: wait
    type: join
    delegate: hand
  - id: report
    type: gate
    message: "{{ wait.outcome }}: {{ wait.summaries }}"
    answers: [done]
"""
BRANCHING = """\
  - id: wait
    type: join
    delegate: hand
  - id: split
    type: condition
    value: wait.outcome
    cases:
      completed:
        - {id: all, type: gate, message: All of it, answers: [done]}
      some_cancelled:
        - {id: some, type: gate, message: Some of it, answers: [done]}
    otherwise: []
"""
BUILT = {"lines": [stand_in_claude.init(), stand_in_claude.result(SUMMARY)]}
BROKEN = {"lines": [stand_in_claude.init(), stand_in_claude.result({"nothing": 1})]}
ASKING_CHILD = (
    CHILD.replace(
        "        summary: {type: string}\n",
        "        summary: {type: string}\n"
        "        outcome: {type: string, enum: [built, needs_info]}\n",
    ).replace("      required: [summary]\n", "      required: [summary, outcome]\n")
    + "    ask: {when: {outcome: [needs_info]}, questions: summary}\n"
)
ASKS = {
    "lines": [
        stand_in_claude.init(),
        stand_in_claude.result({"summary": "Which one?", "outcome": "needs_info"}),
    ]
}
LINK = "  - {id: wait, type: join, delegate: hand}\n"


def settle(client: TestClient, run_id: int, state: str, timeout: float = 60) -> dict:
    """The Run once it is in this state, the observer having looked as often as it takes."""
    deadline = time.monotonic() + timeout
    while True:
        client.app.state.runs.look()
        run = get_run(client, run_id)
        if run["state"] == state:
            return run
        assert time.monotonic() < deadline, f"The Run did not come to {state}: {run}"
        time.sleep(0.05)


def at_a_join(client: TestClient, run: dict) -> dict:
    """The Run, once its `go` has been answered, At a Join."""
    assert answer(client, run["id"], "go").status_code == 200
    return settle(client, run["id"], "at_join")


def output_of(run: dict, key: str) -> dict:
    return next(s for s in run["steps"] if s["key"] == key)["output"]


def keeps_waiting(client: TestClient, run_id: int) -> None:
    """The Run stays At a Join however often it is looked at."""
    for _ in range(5):
        client.app.state.runs.look()
    assert get_run(client, run_id)["state"] == "at_join"


def cancel_children(client: TestClient, run: dict) -> None:
    for child in children_of(client, run):
        client.post(f"/api/runs/{child['id']}/cancel")
    wait_for_supervisor_to_end(client)


def test_a_run_waits_at_a_join_and_goes_on_with_the_outcome_and_summaries_once_all_complete(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, after=JOIN)

    joined = at_a_join(client, run)
    assert joined["steps"][-1]["key"] == "wait"
    assert joined["steps"][-1]["state"] == "running"
    at_gate = settle(client, run["id"], "at_gate")

    assert output_of(at_gate, "wait") == {"outcome": "completed", "summaries": ["built"] * 3}
    assert at_gate["gate"]["message"] == "completed: built\nbuilt\nbuilt"
    assert [c["state"] for c in children_of(client, at_gate)] == ["completed"] * 3


def test_a_run_at_a_join_is_unfinished_so_its_task_can_take_no_other_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, hang(), after=JOIN)
    joined = at_a_join(client, run)

    again = dispatch(client, joined["task_id"], "flow", approved_text("the big one"))

    assert again.status_code == 409, again.text
    cancel_children(client, joined)


def test_a_run_at_a_join_takes_no_place_under_the_cap_so_its_children_run_in_turn(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, hang(), after=JOIN)
    joined = at_a_join(client, run)

    # The cap is one Agent step: the first Child Run has it, and the Run At a Join holds none.
    children = children_of(client, joined)
    assert [c["state"] for c in children] == ["running", "queued", "queued"]
    assert children[1]["queued_for"] == "cap"
    cancel_children(client, joined)


def test_a_failed_child_holds_the_join_until_it_is_retried(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(
        client, tmp_path, workflows, claude, BROKEN, BUILT, BUILT, BUILT, after=JOIN
    )
    at_a_join(client, run)
    first, *others = children_of(client, run)
    settle(client, first["id"], "failed")
    for other in others:
        settle(client, other["id"], "completed")

    keeps_waiting(client, run["id"])
    task = client.get(f"/api/tasks/{first['task_id']}").json()
    body = {"approved": approved_text(task["title"], task["body"])}
    r = retry_run(client, first["id"], body)
    assert r.status_code == 200, r.text
    settle(client, first["id"], "completed")

    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait") == {"outcome": "completed", "summaries": ["built"] * 3}


def test_a_failed_child_is_not_retried_once_its_parent_was_cancelled(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(
        client, tmp_path, workflows, claude, BROKEN, BUILT, BUILT, BUILT, after=JOIN
    )
    at_a_join(client, run)
    first, *others = children_of(client, run)
    settle(client, first["id"], "failed")
    for other in others:
        settle(client, other["id"], "completed")
    keeps_waiting(client, run["id"])

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200

    task = client.get(f"/api/tasks/{first['task_id']}").json()
    body = {"approved": approved_text(task["title"], task["body"])}
    response = retry_run(client, first["id"], body)
    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    assert f"Parent Run {run['id']}" in response.json()["message"]
    assert "Retry the Parent Run" in response.json()["message"]
    assert get_run(client, first["id"])["state"] == "failed"
    wait_for_supervisor_to_end(client)


def test_an_asking_child_keeps_the_join_waiting_until_it_is_answered(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    built = {
        "lines": [
            stand_in_claude.init(),
            stand_in_claude.result({"summary": "built", "outcome": "built"}),
        ]
    }
    _, run = delegating(client, tmp_path, workflows, claude, ASKS, built, built, after=JOIN)
    write_workflow(workflows, "child", ASKING_CHILD)
    at_a_join(client, run)
    first, *others = children_of(client, run)
    asking = settle(client, first["id"], "asking")
    for other in others:
        settle(client, other["id"], "completed")

    keeps_waiting(client, run["id"])
    done = {"summary": "built", "outcome": "built"}
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(done)])
    reply = {"attempt_id": asking["asking"]["attempt_id"], "choice": "answer", "text": "That one."}
    assert client.post(f"/api/runs/{first['id']}/asking", json=reply).status_code == 200
    settle(client, first["id"], "completed")

    at_gate = settle(client, run["id"], "at_gate")
    assert output_of(at_gate, "wait")["outcome"] == "completed"


def test_a_cancelled_child_lets_the_join_complete_as_some_cancelled(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, hang(), BUILT, after=JOIN)
    at_a_join(client, run)
    wait_for_calls(claude, 2)  # the plan, then the first piece
    first, *_ = children_of(client, run)

    assert client.post(f"/api/runs/{first['id']}/cancel").status_code == 200
    wait_for_supervisor_to_end(client)
    at_gate = settle(client, run["id"], "at_gate")

    assert output_of(at_gate, "wait") == {
        "outcome": "some_cancelled",
        "summaries": ["built", "built"],
    }


def test_a_child_cancelled_because_its_task_reached_done_counts_as_some_cancelled(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, hang(), BUILT, after=JOIN)
    at_a_join(client, run)
    wait_for_calls(claude, 2)  # the plan, then the first piece
    first, *_ = children_of(client, run)

    moved(client, first["task_id"], "done")
    wait_for_supervisor_to_end(client)
    at_gate = settle(client, run["id"], "at_gate")

    assert get_run(client, first["id"])["cancelled_by"] == "task_done"
    assert output_of(at_gate, "wait")["outcome"] == "some_cancelled"


def test_a_condition_branches_on_the_outcome_of_the_join(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, hang(), BUILT, after=BRANCHING)
    at_a_join(client, run)
    wait_for_calls(claude, 2)  # the plan, then the first piece
    client.post(f"/api/runs/{children_of(client, run)[0]['id']}/cancel")
    wait_for_supervisor_to_end(client)

    at_gate = settle(client, run["id"], "at_gate")

    assert at_gate["gate"]["step_key"] == "some"


def test_cancelling_a_run_at_a_join_cancels_it_and_its_unfinished_children(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, run = delegating(client, tmp_path, workflows, claude, hang(), after=JOIN)
    joined = at_a_join(client, run)

    assert client.post(f"/api/runs/{joined['id']}/cancel").status_code == 200

    after = get_run(client, run["id"])
    assert (after["state"], after["steps"][-1]["state"]) == ("cancelled", "cancelled")
    assert [c["state"] for c in children_of(client, after)] == ["cancelled"] * 3
    wait_for_supervisor_to_end(client)


def test_children_cancelled_with_their_parent_read_parent_cancelled_and_make_no_news(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    _, run = delegating(client, tmp_path, workflows, claude, hang(), after=JOIN)
    joined = at_a_join(client, run)
    sent_before = len(push_sender.sent)

    assert client.post(f"/api/runs/{joined['id']}/cancel").status_code == 200

    after = get_run(client, run["id"])
    children = children_of(client, after)
    assert after["cancelled_by"] == "user"
    assert [get_run(client, c["id"])["cancelled_by"] for c in children] == ["parent_cancelled"] * 3
    # The only news is the silent settling of the Parent's own Notification, none for a Child.
    news = [json.loads(payload) for _, payload in push_sender.sent[sent_before:]]
    assert news == [
        {"kind": "run", "event": "settled", "run_id": run["id"], "task_id": run["task_id"]}
    ]
    needing = [r["run_id"] for r in client.get("/api/desk").json()["needs_you"]]
    assert not {c["id"] for c in children} & set(needing)
    # A Child Run is never retried on its own.
    response = retry_run(client, children[0]["id"])
    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    wait_for_supervisor_to_end(client)


def test_a_join_is_listed_among_a_projects_unfinished_runs_and_not_among_those_needing_you(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, run = delegating(client, tmp_path, workflows, claude, hang(), after=JOIN)
    joined = at_a_join(client, run)

    summaries = client.get(f"/api/projects/{project['id']}/run-summaries").json()
    needing = client.get("/api/desk").json()["needs_you"]

    assert next(r for r in summaries if r["run_id"] == joined["id"])["state"] == "at_join"
    assert joined["id"] not in [r["run_id"] for r in needing]
    cancel_children(client, joined)


def test_a_join_after_the_delegate_step_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE + LINK)

    assert "wait" not in (entry["unusable_reason"] or "")


@pytest.mark.parametrize(
    "join",
    [
        "  - {id: wait, type: join, delegate: nope}\n",
        "  - {id: wait, type: join, delegate: make}\n",
        "  - {id: wait, type: join, delegate: wait}\n",
    ],
)
def test_a_join_that_names_no_earlier_delegate_step_is_invalid(
    client: TestClient, tmp_path: Path, workflows: Path, join: str
) -> None:
    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE + join)

    assert "delegate" in entry["unusable_reason"]


def test_a_join_before_the_delegate_step_is_invalid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + LINK + DELEGATE)

    assert "delegate" in entry["unusable_reason"]


def test_a_join_without_delegate_is_invalid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    join = "  - {id: wait, type: join}\n"

    entry = entry_of(client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE + join)

    assert entry["unusable_reason"] is not None


def test_a_condition_may_read_only_the_two_outcomes_of_a_join(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    bad = "  - {id: c, type: condition, value: wait.outcome, cases: {other: []}, otherwise: []}\n"

    entry = entry_of(
        client, tmp_path, workflows, HEAD + PLAN + GATE + CREATE + DELEGATE + LINK + bad
    )

    assert "other" in entry["unusable_reason"]
