"""The optional hold: a Run stays Queued while a Plan limit is at or above the threshold you set,
says why, and starts by itself once the limits fall below it (ADR-0017).
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import stand_in_claude
import stand_in_codex
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import GOOD_OUTPUT, dispatched, finished, get_run
from sqlmodel import Session
from test_agent_step_runs import reading
from test_codex_step_adapter import THREAD, rollout_of
from test_projects import make_project
from test_start import started
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.board.models import Task
from cdeck.session_host import LimitUse, Usage

LOOK = """\
version: 1
projects: [{projects}]
steps:
  - id: look
    type: agent
    prompt: Look.
    changes_files: false
"""


def hold(client: TestClient, percent: int | None) -> None:
    client.app.state.runs._plan_hold_percent = percent


def reporting_session(
    client: TestClient, host: FakeSessionHost, project: dict, five: int, seven: int = 10
) -> datetime:
    """A live Session on another Task, which reports the Plan limits; when the 5-hour one resets."""
    other = make_task(client, project["id"], "mine")
    started(client, other["id"])
    resets = datetime.now(UTC) + timedelta(hours=2)
    reported = datetime.now(UTC)
    host.report_usage(
        other["id"],
        Usage(
            None,
            LimitUse(five, resets, reported),
            LimitUse(seven, resets + timedelta(days=3), reported),
        ),
    )
    return resets


CODEX_LOOK = LOOK.replace("steps:", "agent: codex\nsteps:")


def run_on_codex(client: TestClient, task_id: int) -> None:
    """Have the Task's Session, if it has one, be a Codex one."""
    with Session(client.app.state.engine) as db:
        task = db.get(Task, task_id)
        assert task is not None
        task.agent = "codex"
        db.add(task)
        db.commit()


def codex_session(
    client: TestClient, host: FakeSessionHost, project: dict, five: int, seven: int = 10
) -> None:
    """A live Codex Session on another Task, which reports the Plan limits."""
    other = make_task(client, project["id"], "codex-mine")
    started(client, other["id"])
    run_on_codex(client, other["id"])
    resets = datetime.now(UTC) + timedelta(hours=2)
    reported = datetime.now(UTC)
    host.report_usage(
        other["id"],
        Usage(None, LimitUse(five, resets, reported), LimitUse(seven, resets, reported)),
    )


def setup(client: TestClient, tmp_path: Path, workflows: Path, claude: Path) -> tuple[dict, dict]:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )
    return project, make_task(client, project["id"], "work")


def test_a_run_stays_queued_while_a_plan_limit_is_at_the_threshold_then_starts(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    resets = reporting_session(client, session_host, project, five=80)
    hold(client, 80)

    run = dispatched(client, task["id"], "look")
    client.app.state.runs.look()

    assert run["state"] == "queued"
    assert get_run(client, run["id"])["state"] == "queued"
    assert stand_in_claude.calls(claude) == []
    waiting = get_run(client, run["id"])
    assert waiting["queued_for"] == "plan_limit"
    assert datetime.fromisoformat(waiting["queued_reset"]) == resets

    # The limits fall below the threshold, and the Run starts by itself.
    session_host.report_usage(
        next(iter(session_host.live_sessions())).task_id,
        Usage(None, LimitUse(79, resets, datetime.now(UTC)), None),
    )
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert done["queued_for"] is None
    assert len(stand_in_claude.calls(claude)) == 1


def test_the_weekly_limit_holds_too(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    reporting_session(client, session_host, project, five=5, seven=90)
    hold(client, 80)

    run = dispatched(client, task["id"], "look")

    assert run["state"] == "queued"
    assert run["queued_for"] == "plan_limit"


def test_with_no_hold_set_nothing_waits_however_high_the_limits_are(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    reporting_session(client, session_host, project, five=100, seven=100)

    run = dispatched(client, task["id"], "look")

    assert run["state"] == "running"
    assert run["queued_for"] is None
    assert finished(client, run["id"])["state"] == "completed"


def test_unknown_limits_never_hold(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task = setup(client, tmp_path, workflows, claude)
    hold(client, 1)

    run = dispatched(client, task["id"], "look")

    assert run["state"] == "running"
    assert finished(client, run["id"])["state"] == "completed"


def test_a_reading_whose_window_has_reset_is_unknown_and_never_holds(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    other = make_task(client, project["id"], "mine")
    started(client, other["id"])
    gone = datetime.now(UTC) - timedelta(minutes=1)
    session_host.report_usage(other["id"], Usage(None, LimitUse(99, gone, gone), None))
    hold(client, 80)

    run = dispatched(client, task["id"], "look")

    assert run["state"] == "running"


def test_a_hold_never_stops_a_step_that_is_running(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    hold(client, 80)
    run = dispatched(client, task["id"], "look")
    assert run["state"] == "running"

    reporting_session(client, session_host, project, five=95)

    assert finished(client, run["id"])["state"] == "completed"


def test_the_card_summary_says_why_a_run_is_queued(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    resets = reporting_session(client, session_host, project, five=90)
    hold(client, 80)
    run = dispatched(client, task["id"], "look")

    summaries = client.get(f"/api/projects/{project['id']}/run-summaries").json()
    summary = next(s for s in summaries if s["run_id"] == run["id"])

    assert summary["queued_for"] == "plan_limit"
    assert datetime.fromisoformat(summary["queued_reset"]) == resets


def test_a_run_held_by_a_session_says_so(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    started(client, task["id"])

    run = dispatched(client, task["id"], "look")

    assert (run["state"], run["queued_for"], run["queued_reset"]) == ("queued", "session", None)


def test_without_a_session_the_last_steps_final_reading_holds(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(),
            reading("allowed", 0.85, 0.1),
            stand_in_claude.result(GOOD_OUTPUT),
        ],
    )
    finished(client, dispatched(client, task["id"], "look")["id"])
    hold(client, 80)

    second = dispatched(client, make_task(client, project["id"], "next")["id"], "look")

    assert (second["state"], second["queued_for"]) == ("queued", "plan_limit")
    assert second["queued_reset"] == "2027-01-15T08:00:00+00:00"


def test_a_claude_code_step_is_not_held_by_codexs_readings(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    codex_session(client, session_host, project, five=99, seven=99)
    hold(client, 80)

    run = dispatched(client, task["id"], "look")
    done = finished(client, run["id"])

    assert done["state"] == "completed"
    assert len(stand_in_claude.calls(claude)) == 1


def test_a_codex_step_is_not_held_by_claudes_readings(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    write_workflow(workflows, "look", CODEX_LOOK, projects="mine")
    reporting_session(client, session_host, project, five=99, seven=99)
    hold(client, 80)

    run = dispatched(client, task["id"], "look")

    assert run["queued_for"] is None  # Claude Code's limits say nothing of Codex's


def test_a_codex_step_is_held_by_codexs_readings(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    write_workflow(workflows, "look", CODEX_LOOK, projects="mine")
    codex_session(client, session_host, project, five=85)
    hold(client, 80)

    run = dispatched(client, task["id"], "look")

    assert (run["state"], run["queued_for"]) == ("queued", "plan_limit")


def test_the_last_steps_reading_is_the_one_of_the_steps_own_agent(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, codex: Path
) -> None:
    project, task = setup(client, tmp_path, workflows, claude)
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(),
            reading("allowed", 0.95, 0.1),
            stand_in_claude.result(GOOD_OUTPUT),
        ],
    )
    finished(client, dispatched(client, task["id"], "look")["id"])
    hold(client, 80)
    write_workflow(workflows, "look", CODEX_LOOK, projects="mine")

    codex_run = dispatched(client, make_task(client, project["id"], "next")["id"], "look")

    assert codex_run["queued_for"] != "plan_limit"


def test_a_codex_steps_final_reading_from_its_conversation_file_holds_the_next_codex_step(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", CODEX_LOOK, projects="mine")
    resets = int((datetime.now(UTC) + timedelta(hours=2)).timestamp())
    rollout_of(
        tmp_path / "home",
        stand_in_codex.token_count(
            50, rate_limits={"primary": {"used_percent": 90, "resets_at": resets}}
        ),
    )
    stand_in_codex.script(
        codex,
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message(json.dumps(GOOD_OUTPUT)),
            stand_in_codex.turn_completed(),
        ],
    )
    first = make_task(client, project["id"], "first")
    finished(client, dispatched(client, first["id"], "look")["id"])
    hold(client, 80)

    second = dispatched(client, make_task(client, project["id"], "second")["id"], "look")

    assert (second["state"], second["queued_for"]) == ("queued", "plan_limit")
