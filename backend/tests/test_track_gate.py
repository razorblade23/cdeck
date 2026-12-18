"""A Track change that moves up, or that a Run begun by a carried-over Approval would make into
a new Run, holds the Run At a Gate that cdeck records itself (ADR-0026).
"""

from pathlib import Path

import stand_in_claude
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, get_run, models_given, retry_run
from test_run_notifications import sent
from test_track_handover import TRIAGE, returns, runs_of, task_of, triaging
from test_track_run import pick, set_track, track_run
from test_web_push import register
from workflow_helpers import write_workflow


def answer(client: TestClient, run_id: int, text: str):
    return client.post(f"/api/runs/{run_id}/answer", json={"answer": text})


def held(client: TestClient, task: dict, claude: Path, why: str = "Bigger than it looked.") -> dict:
    """A Run of Triage on a `trivial` Task that routes it to `large`, now At a Gate."""
    set_track(client, task["id"], "trivial")
    returns(claude, "large", why, outcome="escalate")
    return finished(client, dispatched(client, task["id"], "triage")["id"])


def test_a_move_up_holds_the_run_at_a_gate_cdeck_adds_with_the_track_unchanged(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)

    run = held(client, task, claude)

    assert run["state"] == "at_gate"
    assert run["gate"]["answers"] == ["go", "no"]
    assert run["gate"]["step_key"] == run["steps"][-1]["key"]
    assert run["gate"]["track_change"] == {
        "from_track": "trivial",
        "to_track": "large",
        "reason": "Bigger than it looked.",
        "workflow_name": "large",
    }
    for text in ("trivial", "large", "Bigger than it looked."):
        assert text in run["gate"]["message"]
    assert task_of(client, task)["track"] == "trivial"
    assert [r["id"] for r in runs_of(client, task)] == [run["id"]]
    assert [o["key"] for o in run["outline"]] == ["triage", "tell"]  # the file's copy


def test_the_follow_on_run_begun_by_go_inherits_the_runs_model(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    set_track(client, task["id"], "trivial")
    returns(claude, "large", "Bigger than it looked.", outcome="escalate")
    run = finished(client, dispatched(client, task["id"], "triage", model="sonnet")["id"])
    assert run["state"] == "at_gate"

    assert answer(client, run["id"], "go").status_code == 200

    follow = get_run(client, get_run(client, run["id"])["follow_on"]["run_id"])
    assert follow["model"] == "sonnet"


def test_the_model_chosen_at_dispatch_carries_through_a_chain_of_follow_on_runs(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    write_workflow(workflows, "small", TRIAGE)  # a Workflow of the Track that itself escalates
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(), stand_in_claude.result(output)]}
            for output in (
                {"outcome": "routed", "size": "small", "why": "One file."},
                {"outcome": "escalate", "size": "large", "why": "Bigger than it looked."},
            )
        ],
    )

    first = finished(client, dispatched(client, task["id"], "triage", model="sonnet")["id"])
    second = finished(client, get_run(client, first["id"])["follow_on"]["run_id"])

    assert (second["workflow_id"], second["state"]) == ("small", "at_gate")
    assert second["model"] == "sonnet"
    assert answer(client, second["id"], "go").status_code == 200
    third = get_run(client, get_run(client, second["id"])["follow_on"]["run_id"])
    assert (third["workflow_id"], third["carried_from"]["run_id"]) == ("large", second["id"])
    assert [first["model"], second["model"], third["model"]] == ["sonnet"] * 3
    assert {r["model_agent"] for r in (first, second, third)} == {"claude-code"}
    assert models_given(claude) == ["sonnet", "sonnet"]  # the Follow-on Run's Agent step too


def test_default_at_dispatch_sends_no_model_and_the_follow_on_run_has_none(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    returns(claude, "small")

    first = finished(client, dispatched(client, task["id"], "triage")["id"])

    follow = get_run(client, first["follow_on"]["run_id"])
    assert (first["model"], follow["model"]) == (None, None)
    assert models_given(claude) == [None]


def test_go_changes_the_track_completes_the_run_and_begins_the_follow_on_approved_by_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    assert answer(client, run["id"], "go").status_code == 200

    ended = get_run(client, run["id"])
    assert ended["state"] == "completed"
    assert [(s["key"], s["state"]) for s in ended["steps"]][-2:] == [
        (run["gate"]["step_key"], "succeeded"),
        ("tell", "skipped"),
    ]
    now = task_of(client, task)
    assert (now["track"], now["track_source"], now["track_reason"]) == (
        "large",
        "escalation",
        "Bigger than it looked.",
    )
    assert now["track_run_id"] == run["id"]
    follow = get_run(client, ended["follow_on"]["run_id"])
    assert (follow["workflow_id"], follow["track"], follow["track_source"]) == (
        "large",
        "large",
        "escalation",
    )
    assert follow["approval"]["gate"] == run["gate"]["step_key"]
    assert follow["approval"]["answer"] == "go"
    assert follow["approval"]["at"] is not None
    assert follow["carried_from"]["run_id"] == run["id"]


def test_no_leaves_the_track_and_completes_the_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    assert answer(client, run["id"], "no").status_code == 200

    ended = get_run(client, run["id"])
    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert "stays" in ended["track_note"]
    assert task_of(client, task)["track"] == "trivial"
    assert [r["id"] for r in runs_of(client, task)] == [run["id"]]


def test_the_gate_offers_only_go_and_no(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)

    response = answer(client, run["id"], "maybe")

    assert (response.status_code, response.json()["reason"]) == (422, "answer_not_offered")
    assert get_run(client, run["id"])["state"] == "at_gate"


def test_the_gate_notifies_and_is_listed_among_runs_at_a_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    project, task = triaging(client, tmp_path, workflows)

    run = held(client, task, claude)

    assert "waiting for your Answer" in sent(push_sender)[-1]["text"]
    listed = client.get(f"/api/projects/{project['id']}/runs").json()
    assert [(r["run_id"], r["state"]) for r in listed] == [(run["id"], "at_gate")]


def test_a_reason_that_looks_like_a_reference_is_shown_as_it_is(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)

    run = held(client, task, claude, why="See {{ issue }} and {{ nothing.here }}.")

    assert "See {{ issue }} and {{ nothing.here }}." in run["gate"]["message"]
    assert run["gate"]["track_change"]["reason"] == "See {{ issue }} and {{ nothing.here }}."


def carried(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> tuple[dict, dict]:
    """A Task and the follow-on Run of a triage that routed it to `small`, which also runs
    Triage, so that the Run carries an Approval over."""
    project, task = triaging(client, tmp_path, workflows)
    pick(client, project["id"], small="triage")
    returns(claude, "small")
    first = finished(client, track_run(client, task["id"]).json()["id"])
    return task, get_run(client, first["follow_on"]["run_id"])


def test_a_change_down_by_a_run_whose_approval_was_carried_over_goes_through_the_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task, second = carried(client, tmp_path, workflows, claude)
    returns(claude, "trivial", "Smaller.", outcome="escalate")

    run = finished(client, second["id"])

    assert run["state"] == "at_gate"
    assert run["gate"]["track_change"]["to_track"] == "trivial"
    assert task_of(client, task)["track"] == "small"
    answer(client, run["id"], "go")
    done = get_run(client, run["id"])
    assert done["state"] == "completed"
    assert task_of(client, task)["track"] == "trivial"
    assert get_run(client, done["follow_on"]["run_id"])["approval"]["answer"] == "go"


def test_a_carried_over_run_that_moves_to_human_needs_no_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task, second = carried(client, tmp_path, workflows, claude)
    returns(claude, "human", "Needs a call.", outcome="escalate")

    ended = finished(client, second["id"])

    assert ended["state"] == "completed"
    assert task_of(client, task)["track"] == "human"
    assert ended["follow_on"] is None


def test_a_carried_over_run_that_names_its_own_track_begins_nothing_and_needs_no_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    task, second = carried(client, tmp_path, workflows, claude)
    returns(claude, "small", "Same.", outcome="escalate")

    ended = finished(client, second["id"])

    assert ended["state"] == "completed"
    assert ended["follow_on"] is None
    assert task_of(client, task)["track"] == "small"


def test_a_run_begun_by_a_go_has_its_own_approval_so_a_move_down_needs_no_gate(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = triaging(client, tmp_path, workflows)
    pick(client, project["id"], large="triage")
    run = held(client, task, claude)
    answer(client, run["id"], "go")
    returns(claude, "small", "Smaller after all.", outcome="escalate")

    follow = finished(client, get_run(client, run["id"])["follow_on"]["run_id"])

    assert follow["state"] == "completed"
    assert task_of(client, task)["track"] == "small"
    assert get_run(client, follow["follow_on"]["run_id"])["workflow_id"] == "small"


def test_a_run_cancelled_at_the_track_gate_is_not_retried(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = triaging(client, tmp_path, workflows)
    run = held(client, task, claude)
    cancelled = client.post(f"/api/runs/{run['id']}/cancel")
    assert cancelled.json()["state"] == "cancelled"

    response = retry_run(client, run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
