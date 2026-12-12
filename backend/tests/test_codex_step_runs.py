"""A Workflow whose Agent step names Codex (ADR-0030): the Run starts the step under the Codex
adapter, records the conversation id once Codex gives it, and a step that died before it has no
conversation to Resume.
"""

import time
from dataclasses import replace
from pathlib import Path

import stand_in_codex
from fake_launcher import FakeLauncher
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import dispatch, dispatched, finished, get_run
from sqlmodel import Session
from test_codex_step_adapter import THREAD, conversation_path
from test_projects import make_project
from test_sync_timer import wait_until
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.agents.launcher import ResumedConversation
from cdeck.workflows.models import Run

FLOW = """\
version: 1
projects: [mine]
agent: codex
steps:
  - id: look
    type: agent
    skill: tdd
    changes_files: false
    prompt: Look at it.
    output:
      type: object
      required: [ok]
      properties:
        ok: {type: boolean}
"""


def run_flow(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW)
    task = make_task(client, project["id"], "Look")
    return finished(client, dispatched(client, task["id"], "look")["id"])


def test_a_codex_step_runs_under_its_adapter_and_records_the_conversation_codex_gave(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    stand_in_codex.script(
        codex,
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message('{"ok": true}'),
            stand_in_codex.turn_completed(),
        ],
    )

    run = run_flow(client, tmp_path, workflows)

    assert run["state"] == "completed"
    [step] = run["steps"]
    assert step["output"] == {"ok": True}
    [attempt] = step["attempts"]
    assert attempt["agent"] == "codex"
    assert attempt["conversation_id"] == THREAD
    assert attempt["tokens"] == {"input": 100, "output": 15, "cache_read": 40}
    assert attempt["cost_usd"] is None
    [call] = stand_in_codex.calls(codex)
    assert call["stdin"] == "$tdd Look at it."  # the skill's invocation is Codex's own
    assert call["argv"][0] == "exec"


def test_a_codex_attempts_conversation_resumes_in_a_session_with_codex(
    client: TestClient,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    codex: Path,
) -> None:
    stand_in_codex.script(
        codex,
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message('{"ok": true}'),
            stand_in_codex.turn_completed(),
        ],
    )
    agents = client.app.state.agents
    agents["codex"] = replace(agents["codex"], installed=True, launcher=FakeLauncher())
    run = run_flow(client, tmp_path, workflows)
    [attempt] = run["steps"][0]["attempts"]

    response = client.post(f"/api/runs/{run['id']}/attempts/{attempt['id']}/resume", json={})

    assert response.status_code == 200, response.text
    assert response.json()["agent"] == "codex"
    [launch] = session_host.launches
    assert launch.agent == "codex"
    assert launch.conversation == ResumedConversation(THREAD)


def test_a_codex_step_that_died_before_its_id_has_no_conversation_to_resume(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    stand_in_codex.script(codex, stderr="Error: login required", exit_code=1)

    run = run_flow(client, tmp_path, workflows)

    assert run["state"] == "failed"
    [attempt] = run["steps"][0]["attempts"]
    assert attempt["conversation_id"] is None
    response = client.post(f"/api/runs/{run['id']}/attempts/{attempt['id']}/resume", json={})
    assert response.status_code == 409
    assert "attempt_not_resumable" in response.text


LIMITED = FLOW.replace("    skill: tdd\n", "    skill: tdd\n    limits: {tokens: 1000}\n")


def test_a_codex_step_past_its_token_limit_fails_as_the_token_limit_with_no_cost(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[stand_in_codex.thread_started(THREAD)],
        rollouts={str(path): [{"type": "session_meta"}]},
        grow={str(path): [stand_in_codex.token_count(n) for n in (400, 1_300, 9_000)]},
        grow_pause=0.3,
        wait_for=str(tmp_path / "never"),
        exit_code=1,
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LIMITED)
    task = make_task(client, project["id"], "Look")

    run = finished(client, dispatched(client, task["id"], "look")["id"])

    assert run["state"] == "failed"
    [step] = run["steps"]
    assert step["failure_reason"] == "token_limit"
    assert "token limit" in step["failure_message"]
    [attempt] = step["attempts"]
    assert attempt["reason"] == "token_limit"
    assert attempt["token_limit"] == 1_000
    assert attempt["limits"]["tokens"] == 1_000
    assert attempt["tokens_used"] >= 1_300
    assert attempt["cost_usd"] is None


def test_a_running_codex_attempt_shows_the_tokens_used_so_far(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[stand_in_codex.thread_started(THREAD)],
        rollouts={str(path): [stand_in_codex.token_count(250)]},
        wait_for=str(tmp_path / "go"),
        last_message='{"ok": true}',
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW)
    task = make_task(client, project["id"], "Look")
    run = dispatched(client, task["id"], "look")

    deadline = time.monotonic() + 20
    while True:
        [attempt] = get_run(client, run["id"])["steps"][0]["attempts"]
        if attempt["tokens_used"] == 250:
            break
        assert time.monotonic() < deadline, attempt
        time.sleep(0.1)

    assert attempt["state"] == "running"
    assert attempt["token_limit"] == 2_000_000
    (tmp_path / "go").write_text("")
    finished(client, run["id"])


def test_a_cancelled_codex_attempt_is_cancelled_and_keeps_its_tokens(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[stand_in_codex.thread_started(THREAD)],
        rollouts={str(path): [stand_in_codex.token_count(5_000)]},
        wait_for=str(tmp_path / "never"),
        record_signals=True,
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW)
    task = make_task(client, project["id"], "Look")
    run = dispatched(client, task["id"], "look")
    wait_until(
        lambda: get_run(client, run["id"])["steps"][0]["attempts"][0]["tokens_used"] == 5_000
    )

    response = client.post(f"/api/runs/{run['id']}/cancel")

    assert response.status_code == 200, response.text
    wait_until(lambda: stand_in_codex.signals(codex) == ["SIGINT"], seconds=30)

    def kept() -> bool:
        client.app.state.runs.look()  # records the facts of a stopped step on its Attempt
        return get_run(client, run["id"])["steps"][0]["attempts"][0]["tokens_used"] is not None

    wait_until(kept, seconds=30)
    final = get_run(client, run["id"])
    assert (final["state"], final["steps"][0]["state"]) == ("cancelled", "cancelled")
    [attempt] = final["steps"][0]["attempts"]
    assert attempt["state"] == "cancelled"
    assert attempt["tokens_used"] == 5_000
    assert attempt["conversation_id"] == THREAD
    assert attempt["cost_usd"] is None


def token_limited_run(client: TestClient, tmp_path: Path, workflows: Path, codex: Path) -> dict:
    """A Run whose Codex step failed as the token limit, with the Agent made to finish next."""
    path = conversation_path(tmp_path / "home")
    stand_in_codex.script(
        codex,
        lines=[stand_in_codex.thread_started(THREAD)],
        rollouts={str(path): [{"type": "session_meta"}]},
        grow={str(path): [stand_in_codex.token_count(n) for n in (400, 1_300, 9_000)]},
        grow_pause=0.3,
        wait_for=str(tmp_path / "never"),
        exit_code=1,
    )
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LIMITED)
    task = make_task(client, project["id"], "Look")
    run = finished(client, dispatched(client, task["id"], "look")["id"])
    assert run["steps"][0]["failure_reason"] == "token_limit"
    return run


def test_a_retry_raises_the_tokens_a_codex_step_may_use(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    run = token_limited_run(client, tmp_path, workflows, codex)
    stand_in_codex.script(
        codex,
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message('{"ok": true}'),
            stand_in_codex.turn_completed(),
        ],
    )

    response = client.post(f"/api/runs/{run['id']}/retry", json={"limits": {"tokens": 50_000}})

    assert response.status_code == 200, response.text
    first, second = response.json()["steps"][0]["attempts"]
    assert first["limits"]["tokens"] == 1_000
    assert (second["limits"]["tokens"], second["token_limit"]) == (50_000, 50_000)
    assert second["limits"]["minutes"] == first["limits"]["minutes"]
    assert finished(client, run["id"])["state"] == "completed"


def test_a_retry_of_a_codex_step_refuses_spend_and_turns(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    run = token_limited_run(client, tmp_path, workflows, codex)

    for limits in ({"usd": 9}, {"turns": 5}):
        response = client.post(f"/api/runs/{run['id']}/retry", json={"limits": limits})
        assert response.status_code == 422, response.text
        assert response.json()["reason"] == "limit_not_taken"
        assert "Codex takes no" in response.json()["message"]
    assert get_run(client, run["id"])["state"] == "failed"  # nothing was begun


def test_a_codex_step_with_a_skill_codex_lacks_fails_as_unknown_skill_and_is_never_launched(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    stand_in_codex.script(codex, skills=["something-else"])

    run = run_flow(client, tmp_path, workflows)

    assert run["state"] == "failed"
    assert run["steps"][0]["failure_reason"] == "unknown_skill"
    assert "tdd" in run["steps"][0]["failure_message"]
    assert stand_in_codex.calls(codex) == []  # nothing was run, so nothing spent
    assert len(stand_in_codex.listings(codex)) == 1


def test_a_plugin_skill_of_codex_matches_by_its_bare_name(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    stand_in_codex.script(
        codex,
        skills=["mattpocock-skills:tdd"],
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message('{"ok": true}'),
            stand_in_codex.turn_completed(),
        ],
    )

    run = run_flow(client, tmp_path, workflows)

    assert run["state"] == "completed"
    assert len(stand_in_codex.calls(codex)) == 1


def test_a_skill_named_with_its_plugin_must_match_in_full(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    stand_in_codex.script(codex, skills=["other-plugin:tdd"])
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW.replace("skill: tdd", "skill: mattpocock-skills:tdd"))
    task = make_task(client, project["id"], "Look")

    run = finished(client, dispatched(client, task["id"], "look")["id"])

    assert run["steps"][0]["failure_reason"] == "unknown_skill"
    assert stand_in_codex.calls(codex) == []


class WatchingLister:
    """Lists what the real lister does, noting whether the database could be written to meanwhile
    and what `stop` it was given.
    """

    def __init__(self, engine, inner) -> None:  # noqa: ANN001
        self._engine, self._inner = engine, inner
        self.writable: list[bool] = []
        self.stops: list[object] = []

    def list_skills(self, working_dir, stop=None):  # noqa: ANN001, ANN201
        from sqlmodel import Session

        from cdeck.db import lock_out_other_changes

        self.stops.append(stop)
        with Session(self._engine) as other:
            other.connection().exec_driver_sql("PRAGMA busy_timeout = 100")
            try:
                lock_out_other_changes(other)
                self.writable.append(True)
            except Exception:  # noqa: BLE001
                self.writable.append(False)
            other.rollback()
        return self._inner.list_skills(working_dir, stop)


def test_skills_are_listed_with_no_lock_held_and_the_apps_stop_event(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    stand_in_codex.script(
        codex,
        skills=["tdd"],
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message('{"ok": true}'),
            stand_in_codex.turn_completed(),
        ],
    )
    runs = client.app.state.runs
    watching = WatchingLister(client.app.state.engine, runs._skill_listers["codex"])
    runs._skill_listers["codex"] = watching

    run = run_flow(client, tmp_path, workflows)

    assert run["state"] == "completed"
    assert watching.writable == [True]
    assert watching.stops == [client.app.state.stopping]


def codex_models_given(codex: Path) -> list[str | None]:
    models = []
    for call in stand_in_codex.calls(codex):
        argv = call["argv"]
        models.append(argv[argv.index("-m") + 1] if "-m" in argv else None)
    return models


def succeeding(codex: Path) -> None:
    stand_in_codex.script(
        codex,
        skills=["tdd"],
        lines=[
            stand_in_codex.thread_started(THREAD),
            stand_in_codex.agent_message('{"ok": true}'),
            stand_in_codex.turn_completed(),
        ],
    )


def offering_models(client: TestClient) -> None:
    """Codex lists the stand-in models, in place of its live list."""
    client.app.state.runs._launchers["codex"] = FakeLauncher()
    agents = client.app.state.agents
    agents["codex"] = replace(agents["codex"], installed=True, launcher=FakeLauncher())


def test_a_codex_step_is_not_given_a_claude_pick_or_default_model(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    succeeding(codex)
    offering_models(client)
    client.put("/api/default-model", json={"agent": "claude-code", "model": "opus"})
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW)
    task = make_task(client, project["id"], "Look")

    run = finished(client, dispatched(client, task["id"], "look", model="sonnet")["id"])

    assert run["state"] == "completed"
    assert codex_models_given(codex) == [None]


def test_a_dispatch_model_applies_only_to_steps_of_its_agent(client: TestClient) -> None:
    offering_models(client)
    runs = client.app.state.runs
    codex_step = {"type": "agent", "id": "look", "agent": "codex", "model": "gpt-6"}
    claude_step = {"type": "agent", "id": "fix", "model": "haiku"}
    run = Run(
        task_id=1,
        workflow_id="w",
        workflow_name="w",
        workflow={"steps": [codex_step, claude_step]},
        task_title="t",
        model="stand-in-small",
        model_agent="codex",
    )

    with Session(client.app.state.engine) as db:
        assert runs._model(db, run, codex_step, runs._adapters["codex"]) == "stand-in-small"
        assert runs._model(db, run, claude_step, runs._adapters["claude-code"]) == "haiku"
        run.model, run.model_agent = "sonnet", "claude-code"
        assert runs._model(db, run, codex_step, runs._adapters["codex"]) == "gpt-6"
        assert runs._model(db, run, claude_step, runs._adapters["claude-code"]) == "sonnet"
        # A model carried over is passed on unchanged, though Codex no longer lists it.
        run.model, run.model_agent = "retired", "codex"
        assert runs._model(db, run, codex_step, runs._adapters["codex"]) == "retired"


def test_a_codex_dispatch_model_is_checked_against_codexs_list_and_recorded_with_it(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    succeeding(codex)
    offering_models(client)
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW)
    task = make_task(client, project["id"], "Look")

    refused = dispatch(client, task["id"], "look", model="sonnet", model_agent="codex")
    run = dispatched(client, task["id"], "look", model="stand-in-small", model_agent="codex")

    assert refused.status_code == 422
    assert refused.json()["reason"] == "unknown_model"
    assert (run["model"], run["model_agent"]) == ("stand-in-small", "codex")
    finished(client, run["id"])
    assert codex_models_given(codex) == ["stand-in-small"]


def test_a_codex_default_model_is_used_only_while_codex_lists_it(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    succeeding(codex)
    offering_models(client)
    client.put("/api/default-model", json={"agent": "codex", "model": "stand-in-large"})
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", FLOW)
    task = make_task(client, project["id"], "Look")

    finished(client, dispatched(client, task["id"], "look")["id"])
    client.app.state.runs._launchers["codex"].models = ()
    finished(client, dispatched(client, task["id"], "look")["id"])

    assert codex_models_given(codex) == ["stand-in-large", None]


def test_a_codex_step_is_given_its_own_model_as_it_is_named(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path
) -> None:
    succeeding(codex)
    client.put("/api/default-model", json={"agent": "claude-code", "model": "opus"})
    project = make_project(client, tmp_path, "mine")
    write_workflow(
        workflows, "look", FLOW.replace("    skill: tdd\n", "    skill: tdd\n    model: gpt-6\n")
    )
    task = make_task(client, project["id"], "Look")

    run = finished(client, dispatched(client, task["id"], "look")["id"])

    assert run["state"] == "completed"
    assert codex_models_given(codex) == ["gpt-6"]
