"""Activity lines (ADR-0034): a one-line summary of a running Agent step, made by a direct call to
a local Backend. The real supervisor, the stand-in `claude` and a stand-in Ollama, over the API.
"""

import json
import logging
import threading
from pathlib import Path

import pytest
import stand_in_claude
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import GOOD_OUTPUT, TRIAGE_LOCAL, attempt_directory, dispatched, finished, get_run
from sqlmodel import Session
from stand_in_ollama import StandInOllama
from test_local_attempts import STEP
from test_projects import make_project
from test_steering import until
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.db import lock_out_other_changes
from cdeck.workflows import activity, records


class Clock:
    """The time the Activity lines go by, which a test moves."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def move(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(client: TestClient) -> Clock:
    found = Clock()
    client.app.state.runs.activity.clock = found
    return found


def make_line(ollama: StandInOllama, line: str = "running tests on the marker helper") -> None:
    """Answer an Activity line's call with the line, and a Model step's with its output."""

    def respond(call: dict) -> str:
        if "line" in call["format"]["properties"]:
            return json.dumps({"line": line})
        return json.dumps(GOOD_OUTPUT)

    ollama.respond = respond


def set_up(client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama) -> dict:
    """A Project with an Agent step Workflow and a Model step Workflow, and a local Backend."""
    body = {"name": "local", "address": ollama.address, "model": "gemma4:e4b", "context_size": 8192}
    assert client.post("/api/backends", json=body).status_code == 201
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    write_workflow(workflows, "label", STEP)
    make_line(ollama)
    return make_task(client, project["id"], "Fix the thing")


def activity_on(client: TestClient, backend: str | None = "local") -> None:
    response = client.put("/api/backends/activity-lines", json={"backend": backend})
    assert response.status_code == 204, response.text


def events_of(client: TestClient, run: dict) -> list[dict]:
    steps = get_run(client, run["id"])["steps"]
    if not steps or not steps[0]["attempts"] or not steps[0]["attempts"][0]["conversation_id"]:
        return []
    return records.read_events(attempt_directory(get_run(client, run["id"])))


def running_agent_step(client: TestClient, claude: Path, task: dict, tmp_path: Path) -> dict:
    """Dispatch an Agent step that has used a tool and then keeps running."""
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.tool_use("Bash", {"command": "pytest"})],
        linger_until=str(tmp_path / "leave"),
    )
    run = dispatched(client, task["id"], "triage")
    until(lambda: any(e.get("kind") == "tool_use" for e in events_of(client, run)))
    return run


def add_event(client: TestClient, run: dict, event: dict) -> None:
    directory = attempt_directory(get_run(client, run["id"]))
    with open(directory / "events.jsonl", "a") as f:
        f.write(json.dumps(event) + "\n")


def look(client: TestClient) -> None:
    client.app.state.runs.look()
    client.app.state.runs.activity.wait()


def attempt(client: TestClient, run: dict) -> dict:
    return get_run(client, run["id"])["steps"][0]["attempts"][0]


def finish(tmp_path: Path) -> None:
    (tmp_path / "leave").write_text("")


TEXT = {"kind": "text", "text": "Now the tests."}
TOOL = {"kind": "tool_use", "summary": "Bash pytest -q"}


# --- what an Activity line is -----------------------------------------------------------------


def test_a_running_agent_step_gets_a_line_from_one_local_call_and_not_from_claude(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    claude_calls = len(stand_in_claude.calls(claude))

    look(client)

    [call] = ollama.calls
    assert ollama.paths == ["/api/chat"]
    assert call["model"] == "gemma4:e4b"
    # The answer is short and comes without thinking first.
    assert call["options"] == {"temperature": 0, "num_ctx": 8192, "num_predict": 100}
    assert call["think"] is False
    assert call["format"]["required"] == ["line"] and "tools" not in call
    [message] = call["messages"]
    for told in ("Fix the thing", "triage", "Previous line: (none yet)", "Bash pytest"):
        assert told in message["content"]
    shown = attempt(client, run)
    assert shown["activity_line"] == "running tests on the marker helper"
    assert shown["activity_at"]
    assert len(stand_in_claude.calls(claude)) == claude_calls
    finish(tmp_path)
    finished(client, run["id"])


def test_there_is_no_line_while_the_setting_is_off_and_it_is_off_by_default(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    assert client.get("/api/backends").json()["activity_backend"] is None
    run = running_agent_step(client, claude, task, tmp_path)

    look(client)

    assert ollama.calls == []
    assert attempt(client, run)["activity_line"] is None
    finish(tmp_path)
    finished(client, run["id"])


def test_a_line_is_hidden_once_the_setting_goes_off_and_comes_back_with_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    look(client)

    activity_on(client, None)
    assert attempt(client, run)["activity_line"] is None
    activity_on(client)
    assert attempt(client, run)["activity_line"] == "running tests on the marker helper"
    finish(tmp_path)
    finished(client, run["id"])


def test_removing_the_named_backend_turns_the_setting_off(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    assert client.get("/api/backends").json()["activity_backend"] == "local"

    assert client.delete("/api/backends/local").status_code == 204
    assert client.get("/api/backends").json()["activity_backend"] is None
    body = {"name": "local", "address": ollama.address, "model": "m"}
    assert client.post("/api/backends", json=body).status_code == 201  # same name again
    assert client.get("/api/backends").json()["activity_backend"] is None


def test_the_setting_follows_its_backend_when_it_is_renamed(
    client: TestClient, tmp_path: Path, workflows: Path, ollama: StandInOllama
) -> None:
    set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    body = {"name": "other", "address": ollama.address, "model": "m"}

    assert client.put("/api/backends/local", json=body).status_code == 200

    assert client.get("/api/backends").json()["activity_backend"] == "other"


def test_the_setting_must_name_a_backend_that_exists(client: TestClient) -> None:
    response = client.put("/api/backends/activity-lines", json={"backend": "nowhere"})

    assert response.status_code == 404
    assert "backend_not_found" in response.text


def test_only_agent_steps_get_a_line_not_model_steps(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    client.put("/api/backends/local-cap", json={"cap": 2})
    ollama.hang = True
    run = dispatched(client, task["id"], "label")
    until(lambda: ollama.calls)
    asked = len(ollama.calls)

    look(client)

    assert len(ollama.calls) == asked  # no round for the Model step's Attempt
    ollama.hang = False
    ollama.release()
    finished(client, run["id"])


# --- frequency --------------------------------------------------------------------------------


def test_at_most_one_line_a_minute_and_only_after_new_activity(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    look(client)
    assert len(ollama.calls) == 1

    # New activity, but not a minute yet: no round.
    add_event(client, run, TEXT)
    clock.move(activity.INTERVAL_SECONDS - 1)
    look(client)
    assert len(ollama.calls) == 1

    # A minute on, and the text since the last line is new: a round.
    make_line(ollama, "reading the test output")
    clock.move(1)
    look(client)
    assert len(ollama.calls) == 2
    assert attempt(client, run)["activity_line"] == "reading the test output"
    content = ollama.calls[1]["messages"][0]["content"]
    assert "Previous line: running tests on the marker helper" in content
    assert "Now the tests." in content
    assert "Bash pytest" not in content  # the events since the last line only

    # A minute on again, but nothing new since: skipped, however long it is.
    clock.move(10 * activity.INTERVAL_SECONDS)
    look(client)
    assert len(ollama.calls) == 2

    # Tool results and notes are not new activity.
    add_event(client, run, {"kind": "tool_result", "status": "ok"})
    add_event(client, run, {"kind": "note", "text": "hm"})
    look(client)
    assert len(ollama.calls) == 2

    # A tool use is.
    add_event(client, run, TOOL)
    look(client)
    assert len(ollama.calls) == 3
    finish(tmp_path)
    finished(client, run["id"])


def next_round_after(
    client: TestClient, run: dict, ollama: StandInOllama, clock: Clock, wait: float
):
    """Show that, with new activity, no round starts a second before `wait` and one does at it."""
    asked = len(ollama.calls)
    add_event(client, run, TEXT)
    clock.move(wait - 1)
    look(client)
    assert len(ollama.calls) == asked, f"a round before {wait} s"
    clock.move(1)
    look(client)
    assert len(ollama.calls) == asked + 1, f"no round at {wait} s"


def test_the_minute_counts_from_the_end_of_the_previous_round(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)

    def slow(call: dict) -> str:
        clock.move(50)  # the answer takes most of a minute
        return json.dumps({"line": "slowly"})

    ollama.respond = slow
    look(client)
    assert attempt(client, run)["activity_line"] == "slowly"

    # A minute after the round began, but only 10 seconds after it ended: no round.
    add_event(client, run, TEXT)
    clock.move(activity.INTERVAL_SECONDS - 50)
    look(client)
    assert len(ollama.calls) == 1

    # A minute after it ended: a round.
    clock.move(50)
    look(client)
    assert len(ollama.calls) == 2
    finish(tmp_path)
    finished(client, run["id"])


def test_failed_rounds_in_a_row_wait_longer_each_time_and_one_line_ends_it(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    ollama.status, ollama.text = 500, "boom"
    look(client)  # the first failure
    assert len(ollama.calls) == 1

    # Doubled after each failure in a row, up to ten minutes.
    for wait in (120, 240, 480, 600, 600):
        next_round_after(client, run, ollama, clock, wait)
    assert activity.wait_after(0) == activity.INTERVAL_SECONDS
    assert activity.wait_after(100) == activity.BACKOFF_LIMIT_SECONDS

    # One line, and the wait is a minute again.
    ollama.status, ollama.text = 200, None
    make_line(ollama, "back again")
    next_round_after(client, run, ollama, clock, 600)
    assert attempt(client, run)["activity_line"] == "back again"
    next_round_after(client, run, ollama, clock, activity.INTERVAL_SECONDS)
    finish(tmp_path)
    finished(client, run["id"])


def test_a_round_skipped_for_want_of_room_does_not_count_as_a_failure(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    ollama.status, ollama.text = 500, "boom"
    look(client)  # one failure: the wait is two minutes

    # A Model step holds the one slot when the round is due: it is skipped.
    ollama.status, ollama.text = 200, None
    ollama.hang = True
    other = make_task(client, task["project_id"], "Holds the slot")
    model = dispatched(client, other["id"], "label")
    until(lambda: len(ollama.calls) == 2)
    add_event(client, run, TEXT)
    clock.move(2 * activity.INTERVAL_SECONDS)
    look(client)
    assert len(ollama.calls) == 2
    ollama.hang = False
    ollama.release()
    finished(client, model["id"])

    # The round that then runs fails, the second in a row, not the third.
    ollama.status, ollama.text = 500, "boom"
    clock.move(activity.RETRY_SECONDS)
    look(client)
    assert len(ollama.calls) == 3
    next_round_after(client, run, ollama, clock, 4 * activity.INTERVAL_SECONDS)
    finish(tmp_path)
    finished(client, run["id"])


def test_a_line_dropped_because_the_setting_changed_does_not_change_the_wait(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    ollama.status, ollama.text = 500, "boom"
    look(client)  # one failure: the wait is two minutes

    # The next round's line comes after the setting went off, and is not kept.
    ollama.status, ollama.text = 200, None
    ollama.hang = True
    add_event(client, run, TEXT)
    clock.move(2 * activity.INTERVAL_SECONDS)
    client.app.state.runs.look()
    until(lambda: len(ollama.calls) == 2)
    activity_on(client, None)
    ollama.hang = False
    ollama.release()
    client.app.state.runs.activity.wait()
    activity_on(client)
    assert attempt(client, run)["activity_line"] is None

    # Still one failure: neither reset nor raised.
    ollama.status, ollama.text = 500, "boom"
    next_round_after(client, run, ollama, clock, 2 * activity.INTERVAL_SECONDS)
    finish(tmp_path)
    finished(client, run["id"])


def test_generation_does_not_wait_for_anyone_to_view_the_run(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)

    look(client)  # no request for the Run has been made since it started

    assert len(ollama.calls) == 1
    finish(tmp_path)
    finished(client, run["id"])


# --- the local cap ----------------------------------------------------------------------------


def test_a_round_needs_a_free_slot_and_is_skipped_not_queued_without_one(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    other = make_task(client, task["project_id"], "Holds the slot")
    ollama.hang = True
    model = dispatched(client, other["id"], "label")
    until(lambda: ollama.calls)
    run = running_agent_step(client, claude, task, tmp_path)

    look(client)  # the one slot is a Model step's
    assert len(ollama.calls) == 1
    assert attempt(client, run)["activity_line"] is None

    ollama.hang = False
    ollama.release()
    finished(client, model["id"])
    look(client)  # too soon: a skipped round is looked at again after a few seconds
    assert len(ollama.calls) == 1
    clock.move(activity.RETRY_SECONDS)
    look(client)  # the skipped round used no interval
    assert len(ollama.calls) == 2
    assert attempt(client, run)["activity_line"]
    finish(tmp_path)
    finished(client, run["id"])


def test_a_queued_local_model_step_held_up_for_another_reason_does_not_stop_a_round(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    session_host: FakeSessionHost,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    client.put("/api/backends/local-cap", json={"cap": 2})
    waiting_task = make_task(client, task["project_id"], "Waits for its Session")
    session_host.open(waiting_task["id"])
    queued = dispatched(client, waiting_task["id"], "label")
    assert queued["state"] == "queued"
    assert get_run(client, queued["id"])["queued_for"] == "session"
    run = running_agent_step(client, claude, task, tmp_path)

    look(client)  # a slot is free, and the Model step waits for its Session, not for a slot

    assert len(ollama.calls) == 1
    assert attempt(client, run)["activity_line"]
    session_host.end(waiting_task["id"])
    finished(client, queued["id"])
    finish(tmp_path)
    finished(client, run["id"])


def test_finding_room_and_holding_it_wait_for_the_write_lock_admission_takes(
    client: TestClient,
) -> None:
    lines = client.app.state.runs.activity
    holder = Session(client.app.state.engine)
    lock_out_other_changes(holder)  # as admission does while it counts the running Attempts
    done = threading.Event()
    got: list[bool] = []

    def take() -> None:
        got.append(lines._take_slot(1))
        done.set()

    thread = threading.Thread(target=take)
    thread.start()
    assert not done.wait(0.5)  # it waits its turn
    assert lines.in_flight() == 0
    holder.rollback()
    holder.close()
    thread.join(10)

    assert got == [True]
    assert lines.in_flight() == 1


def test_the_local_cap_is_not_overshot_by_rounds_started_together(client: TestClient) -> None:
    lines = client.app.state.runs.activity  # the cap is one, and nothing runs
    barrier = threading.Barrier(6)
    got: list[bool] = []

    def take(attempt_id: int) -> None:
        barrier.wait()
        got.append(lines._take_slot(attempt_id))

    threads = [threading.Thread(target=take, args=(i,)) for i in range(1, 7)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)

    assert sorted(got) == [False] * 5 + [True]
    assert lines.in_flight() == 1


def test_one_attempt_that_cannot_be_offered_does_not_stop_the_others(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    client.put("/api/backends/local-cap", json={"cap": 2})
    first = running_agent_step(client, claude, task, tmp_path)
    other_project = make_project(client, tmp_path, "elsewhere")  # a Project runs one at a time
    write_workflow(workflows, "triage-too", TRIAGE_LOCAL, projects="elsewhere")
    second_task = make_task(client, other_project["id"], "The other")
    second = dispatched(client, second_task["id"], "triage-too")
    until(lambda: any(e.get("kind") == "tool_use" for e in events_of(client, second)))
    real = activity.build_prompt
    calls = []

    def build(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise ValueError("a prompt that can't be built")
        return real(*args, **kwargs)

    monkeypatch.setattr(activity, "build_prompt", build)

    with caplog.at_level(logging.ERROR, logger="cdeck.workflows.activity"):
        look(client)

    assert any("Attempt" in r.message for r in caplog.records)
    assert len(calls) == 2  # the second Attempt was still offered
    assert len(ollama.calls) == 1
    assert client.app.state.runs.activity.in_flight() == 0  # the failed offer held no slot
    assert attempt(client, first)["activity_line"] is None
    assert attempt(client, second)["activity_line"]

    look(client)  # the one that could not be offered is not tried again on every look
    assert len(calls) == 2
    finish(tmp_path)
    finished(client, first["id"])
    finished(client, second["id"])


def test_a_look_reads_only_the_events_added_since_the_last(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    look(client)
    monkeypatch.setattr(
        records, "read_events", lambda *a: pytest.fail("the whole log is read again")
    )
    add_event(client, run, TEXT)
    clock.move(activity.INTERVAL_SECONDS)

    look(client)

    assert len(ollama.calls) == 2
    content = ollama.calls[1]["messages"][0]["content"]
    assert "Now the tests." in content and "Bash pytest" not in content
    finish(tmp_path)
    finished(client, run["id"])


def test_a_line_not_yet_written_whole_is_read_once_it_is(tmp_path: Path) -> None:
    (tmp_path / "events.jsonl").write_text(json.dumps(TEXT) + "\n" + '{"kind": "te')
    known = activity._Round()

    known.read_new(tmp_path)
    assert known.pending == [TEXT]

    with open(tmp_path / "events.jsonl", "a") as f:
        f.write('xt", "text": "more"}\n')
    known.read_new(tmp_path)
    assert known.pending == [TEXT, {"kind": "text", "text": "more"}]


def test_a_round_in_flight_holds_a_slot_so_a_model_step_waits_for_it(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    ollama.hang = True
    client.app.state.runs.look()
    until(lambda: ollama.calls)
    assert client.app.state.runs.activity.in_flight() == 1
    other = make_task(client, task["project_id"], "Wants the slot")

    model = dispatched(client, other["id"], "label")

    assert model["state"] == "queued"
    assert get_run(client, model["id"])["queued_for"] == "cap"
    ollama.hang = False
    ollama.release()
    client.app.state.runs.activity.wait()
    assert client.app.state.runs.activity.in_flight() == 0
    assert finished(client, model["id"])["state"] == "completed"
    finish(tmp_path)
    finished(client, run["id"])


# --- the prompt -------------------------------------------------------------------------------


def test_events_are_rendered_as_the_log_shows_them_newest_last() -> None:
    events = [
        {"kind": "text", "text": "Looking."},
        {"kind": "tool_use", "summary": "Bash ls"},
        {"kind": "tool_result", "status": "error"},
        {"kind": "tool_result", "status": "ok"},
        {"kind": "permission_denial", "summary": "Bash gh issue"},
        {"kind": "note", "text": "Claude Code started."},
        {"kind": "usage", "cost_usd": 1},
    ]

    prompt = activity.build_prompt("Fix it", "triage", "was looking", events, 16384)

    shown = ["Looking.", "Bash ls", "The tool failed.", "The tool finished."]
    assert prompt.endswith("\n".join([*shown, "Denied: Bash gh issue"]))
    assert "Task: Fix it" in prompt and "Step: triage" in prompt
    assert "Previous line: was looking" in prompt


def test_the_oldest_events_are_trimmed_to_fit_the_hard_cap() -> None:
    events = [{"kind": "text", "text": f"event {n:03d} " + "x" * 90} for n in range(200)]

    prompt = activity.build_prompt("T", "s", None, events, 1_000_000)

    assert len(prompt) <= activity.PROMPT_LIMIT
    assert prompt.endswith("event 199 " + "x" * 90)
    assert "event 000" not in prompt


def test_the_oldest_events_are_trimmed_to_fit_a_small_context() -> None:
    events = [{"kind": "text", "text": f"event {n:03d} " + "x" * 90} for n in range(200)]
    context = 1024 + 400  # the answer's room, and a little more

    prompt = activity.build_prompt("T", "s", None, events, context)

    needed = -(-(len(prompt) + len(json.dumps(activity.SCHEMA))) // 3) + 1024
    assert needed <= context
    assert prompt.endswith("event 199 " + "x" * 90)


def test_one_event_too_big_for_the_prompt_is_cut_from_its_start() -> None:
    prompt = activity.build_prompt("T", "s", None, [{"kind": "text", "text": "y" * 50_000}], 16384)

    assert len(prompt) <= activity.PROMPT_LIMIT
    assert prompt.endswith("yyyy")


def test_an_oversized_log_never_fails_as_prompt_too_long(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    # A context that barely leaves room for the answer.
    body = {"name": "local", "address": ollama.address, "model": "m", "context_size": 1500}
    assert client.put("/api/backends/local", json=body).status_code == 200
    run = running_agent_step(client, claude, task, tmp_path)
    for n in range(300):
        add_event(client, run, {"kind": "text", "text": f"event {n} " + "z" * 200})

    look(client)

    assert len(ollama.calls) == 1
    assert attempt(client, run)["activity_line"]
    finish(tmp_path)
    finished(client, run["id"])


# --- the answer -------------------------------------------------------------------------------


def test_the_answer_is_cut_to_80_characters() -> None:
    assert activity.parse_line(json.dumps({"line": "a" * 200})) == "a" * 80
    assert activity.parse_line(json.dumps({"line": "  two\n lines  "})) == "two lines"


@pytest.mark.parametrize(
    "content", ["not json", "[]", '{"line": 3}', '{"other": "x"}', '{"line": ""}']
)
def test_an_answer_that_is_not_a_line_is_none(content: str) -> None:
    assert activity.parse_line(content) is None


def test_a_long_answer_is_stored_cut(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    make_line(ollama, "w" * 200)
    run = running_agent_step(client, claude, task, tmp_path)

    look(client)

    assert attempt(client, run)["activity_line"] == "w" * 80
    finish(tmp_path)
    finished(client, run["id"])


# --- failure ----------------------------------------------------------------------------------


@pytest.mark.parametrize("failure", ["down", "status", "schema", "not_json"])
def test_a_failed_round_keeps_the_previous_line_logs_and_is_tried_again(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    look(client)
    add_event(client, run, TEXT)
    clock.move(activity.INTERVAL_SECONDS)
    if failure == "down":
        ollama.stop()
    elif failure == "status":
        ollama.status, ollama.text = 500, "boom"
    elif failure == "schema":
        ollama.respond = lambda call: json.dumps({"other": "x"})
    else:
        ollama.respond = lambda call: "no json"

    with caplog.at_level(logging.WARNING, logger="cdeck.workflows.activity"):
        look(client)

    shown = attempt(client, run)
    assert shown["activity_line"] == "running tests on the marker helper"
    assert any("No Activity line" in r.message for r in caplog.records)
    got = get_run(client, run["id"])
    assert got["state"] == "running" and got["steps"][0]["state"] == "running"

    # The next round tries again, after a longer wait, and the events not yet taken in are
    # still sent.
    if failure != "down":
        ollama.status, ollama.text = 200, None
        make_line(ollama, "recovered")
        clock.move(2 * activity.INTERVAL_SECONDS)
        look(client)
        assert attempt(client, run)["activity_line"] == "recovered"
        assert "Now the tests." in ollama.calls[-1]["messages"][0]["content"]
    finish(tmp_path)
    finished(client, run["id"])


def test_a_backend_that_is_too_slow_fails_the_round_at_the_time_limit(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    monkeypatch.setattr(activity, "ANSWER_SECONDS", 0.3)
    run = running_agent_step(client, claude, task, tmp_path)
    ollama.hang = True

    look(client)

    assert len(ollama.calls) == 1
    assert attempt(client, run)["activity_line"] is None
    assert client.app.state.runs.activity.in_flight() == 0
    ollama.hang = False
    ollama.release()
    finish(tmp_path)
    finished(client, run["id"])


# --- storage ----------------------------------------------------------------------------------


def test_the_line_is_not_shown_once_the_attempt_has_ended_and_is_kept_for_a_restart(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    look(client)
    assert attempt(client, run)["activity_line"]

    # Another Runs, as after a restart, reads it from the database.
    assert client.get(f"/api/runs/{run['id']}").json()["steps"][0]["attempts"][0]["activity_line"]
    assert client.get("/api/desk").json()["in_progress"][0]["activity_line"]

    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
    )
    finish(tmp_path)
    ended = finished(client, run["id"])
    assert ended["steps"][0]["attempts"][0]["activity_line"] is None
    assert ended["steps"][0]["attempts"][0]["activity_at"] is None


def test_only_the_latest_line_is_kept(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    ollama: StandInOllama,
    clock: Clock,
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)
    look(client)
    first = attempt(client, run)
    add_event(client, run, TEXT)
    make_line(ollama, "second line")
    clock.move(activity.INTERVAL_SECONDS)

    look(client)

    second = attempt(client, run)
    assert second["activity_line"] == "second line"
    assert second["activity_at"] >= first["activity_at"]
    finish(tmp_path)
    finished(client, run["id"])


def test_the_desk_in_progress_item_carries_the_line_only_while_on(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    task = set_up(client, tmp_path, workflows, ollama)
    activity_on(client)
    run = running_agent_step(client, claude, task, tmp_path)

    assert client.get("/api/desk").json()["in_progress"][0]["activity_line"] is None  # none yet
    look(client)
    [item] = client.get("/api/desk").json()["in_progress"]
    assert item["run_id"] == run["id"]
    assert item["activity_line"] == "running tests on the marker helper"
    assert item["activity_at"]

    activity_on(client, None)
    assert client.get("/api/desk").json()["in_progress"][0]["activity_line"] is None
    finish(tmp_path)
    finished(client, run["id"])
