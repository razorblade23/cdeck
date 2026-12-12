"""Workflow steps name their Agent (ADR-0030): the file's `agent:`, each Agent's limits, the grants
it can't be given, and the Attempt that records it.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
import stand_in_claude
from alembic import command
from alembic.config import Config
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from sqlalchemy import inspect, text
from test_file_changing_steps import LOOK as BUILD
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

from cdeck.config import Settings
from cdeck.db import MIGRATIONS_DIR, make_engine
from cdeck.main import create_app
from cdeck.workflows.models import Attempt
from cdeck.workflows.runs import default_limits

HEAD = "version: 1\nprojects: [mine]\n"


def step(agent: str | None = None, limits: str = "", grants: str = "") -> str:
    lines = ["  - id: work", "    type: agent", "    changes_files: false", "    prompt: Go."]
    if agent:
        lines.append(f"    agent: {agent}")
    if limits:
        lines.append(f"    limits: {limits}")
    if grants:
        lines.append(f"    grants: [{grants}]")
    return "\n".join(lines) + "\n"


SOCKETS = "grants:\n  sock: {unix_sockets: true}\n"


def reason_of(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> str | None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    return next(e for e in listed(client, task["id"]) if e["id"] == "flow")["unusable_reason"]


def test_a_file_with_no_agent_means_claude_code_and_takes_its_limits(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + "steps:\n" + step(limits="{usd: 2, turns: 10}")

    assert reason_of(client, tmp_path, workflows, text) is None


def test_the_agent_may_be_named_for_the_file(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    file_level = HEAD + "agent: claude-code\nsteps:\n" + step()

    assert reason_of(client, tmp_path, workflows, file_level) is None


def test_the_agent_may_be_named_for_a_step(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    assert reason_of(client, tmp_path, workflows, HEAD + "steps:\n" + step("claude-code")) is None


def test_an_unknown_agent_is_refused(client: TestClient, tmp_path: Path, workflows: Path) -> None:
    reason = reason_of(client, tmp_path, workflows, HEAD + "steps:\n" + step("gemini"))

    assert reason is not None
    assert "gemini" in reason


def test_claude_code_refuses_tokens(client: TestClient, tmp_path: Path, workflows: Path) -> None:
    reason = reason_of(
        client, tmp_path, workflows, HEAD + "steps:\n" + step(limits="{tokens: 1000}")
    )

    assert reason is not None
    assert "tokens" in reason
    assert "Claude Code" in reason


@pytest.mark.parametrize("limits", ["{usd: 2}", "{turns: 5}"])
def test_codex_refuses_usd_and_turns(
    client: TestClient, tmp_path: Path, workflows: Path, limits: str
) -> None:
    reason = reason_of(
        client, tmp_path, workflows, HEAD + "steps:\n" + step("codex", limits=limits)
    )

    assert reason is not None
    assert "Codex" in reason
    assert limits.strip("{}").split(":")[0] in reason


def test_codex_refuses_the_unix_sockets_grant(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + SOCKETS + "steps:\n" + step("codex", grants="sock")

    reason = reason_of(client, tmp_path, workflows, text)

    assert reason is not None
    assert "unix_sockets" in reason
    assert "Codex" in reason


def test_codex_refuses_a_grant_reading_its_login(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    grants = "grants:\n  login: {read: ['~/.codex/auth.json']}\n"
    text = HEAD + grants + "steps:\n" + step("codex", grants="login")

    reason = reason_of(client, tmp_path, workflows, text)

    assert reason is not None
    assert "login" in reason and "~/.codex/auth.json" in reason


def test_codex_may_be_granted_domains_web_tools_and_skills(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    grants = (
        "grants:\n  net: {domains: [example.com], web_tools: true, read: ['~/.codex/skills']}\n"
    )
    text = HEAD + grants + "steps:\n" + step("codex", grants="net")

    assert reason_of(client, tmp_path, workflows, text) is None


def test_a_file_level_codex_gives_each_agent_step_that_agent(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + "agent: codex\n" + "steps:\n" + step(limits="{usd: 2}")

    reason = reason_of(client, tmp_path, workflows, text)

    assert reason is not None
    assert "Codex" in reason


def test_a_step_may_name_another_agent_than_the_file(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + "agent: codex\nsteps:\n" + step("claude-code", limits="{usd: 2}")

    assert reason_of(client, tmp_path, workflows, text) is None


def test_a_codex_step_is_accepted_now_that_codex_has_a_step_adapter(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + "steps:\n" + step("codex", limits="{tokens: 500}")

    assert reason_of(client, tmp_path, workflows, text) is None


def test_each_agent_has_its_default_limits() -> None:
    assert default_limits("claude-code") == {"minutes": 30, "usd": 5.0, "turns": None}
    assert default_limits("codex") == {"minutes": 30, "tokens": 2_000_000}


def test_a_claude_code_attempt_records_its_agent_and_has_no_token_limit(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "build", BUILD, projects="mine")
    task = make_task(client, project["id"], "Build")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()])
    run = finished(client, dispatched(client, task["id"], "build")["id"])

    attempt = run["steps"][0]["attempts"][0]

    assert attempt["agent"] == "claude-code"
    assert attempt["token_limit"] is None
    assert attempt["conversation_id"] is not None


def test_an_attempt_with_no_conversation_id_is_never_offered_for_resume(
    client: TestClient,
    session_host: FakeSessionHost,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "build", BUILD, projects="mine")
    task = make_task(client, project["id"], "Build")
    stand_in_claude.script(claude, lines=[stand_in_claude.init()])
    run = finished(client, dispatched(client, task["id"], "build")["id"])
    attempt = run["steps"][0]["attempts"][0]
    from sqlmodel import Session

    with Session(client.app.state.engine) as db:
        stored = db.get(Attempt, attempt["id"])
        stored.conversation_id = None
        db.add(stored)
        db.commit()

    shown = client.get(f"/api/runs/{run['id']}").json()["steps"][0]["attempts"][0]
    response = client.post(f"/api/runs/{run['id']}/attempts/{attempt['id']}/resume", json={})

    assert shown["conversation_id"] is None
    assert response.status_code == 409
    assert response.json()["reason"] == "attempt_not_resumable"
    assert session_host.launches == []


def test_existing_attempts_are_claude_code_after_migration(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    engine = make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0038")
        conn.execute(
            text(
                "insert into project (id, name, working_dir, github_repo, archived, created_at,"
                " updated_at) values (1, 'p', '/x', null, 0, '2026-01-01', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                'insert into task (id, project_id, title, "column", position, created_at,'
                " updated_at) values (1, 1, 't', 'later', 0, '2026-01-01', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "insert into run (id, task_id, workflow_id, workflow_name, workflow, state,"
                " task_title, created_at) values (1, 1, 'w', 'w', '{}', 'completed', 't',"
                " :now)"
            ),
            {"now": datetime.now(UTC).isoformat()},
        )
        conn.execute(
            text(
                "insert into step (id, run_id, key, position, type, state, took_otherwise,"
                " accepted, started_at) values (1, 1, 'a', 0, 'agent', 'succeeded', 0, 0, :now)"
            ),
            {"now": datetime.now(UTC).isoformat()},
        )
        conn.execute(
            text(
                "insert into attempt (id, step_id, number, state, conversation_id, directory,"
                " limits, started_at) values (1, 1, 1, 'succeeded', 'abc', '/d', '{}', :now)"
            ),
            {"now": datetime.now(UTC).isoformat()},
        )
        command.upgrade(config, "head")
    with engine.connect() as conn:
        row = conn.execute(text("select agent, conversation_id, token_limit from attempt")).one()
        columns = {c["name"]: c for c in inspect(conn).get_columns("attempt")}
    engine.dispose()

    assert tuple(row) == ("claude-code", "abc", None)
    assert columns["conversation_id"]["nullable"] is True
    assert columns["agent"]["nullable"] is False


def test_the_app_starts_on_a_migrated_database(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    with TestClient(create_app(Settings(database_url=url), session_host=FakeSessionHost())) as c:
        assert c.get("/api/projects").status_code == 200


def test_codex_refuses_the_command_minutes_grant_instead_of_ignoring_it(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + "grants:\n  slow: {command_minutes: 20}\n"
        + "steps:\n"
        + step("codex", grants="slow")
    )

    reason = reason_of(client, tmp_path, workflows, text)

    assert reason is not None
    assert "command_minutes" in reason and "Codex" in reason


def test_claude_code_takes_the_command_minutes_grant(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + "grants:\n  slow: {command_minutes: 20}\n" + "steps:\n" + step(grants="slow")

    assert reason_of(client, tmp_path, workflows, text) is None
