"""A Grant whose read path is refused, over HTTP: its file is unusable, and a Step does not start
once a path of its Grants has become refused (ADR-0013).
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
import stand_in_claude
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import TRIAGE_LOCAL, dispatch, dispatched, finished, get_run
from test_agent_step_runs import succeeds
from test_failure_retry import FAILS_ON, retry
from test_projects import make_project
from test_start import started
from test_tasks import make_task
from test_triggers import add, runs_of, synced_project, task_of
from workflow_helpers import listed, write_workflow

from cdeck.config import Settings
from cdeck.main import create_app

GATE_ONLY = """\
version: 1
projects: [mine]
grants:
  tools: {{read: ['{path}']}}
steps:
  - {{id: ask, type: gate, message: Go, answers: [go]}}
"""

GRANT = "grants:\n  tools: {{read: [~/tools]}}\nsteps:\n"
STEP = "    changes_files: false\n    grants: [tools]\n"


def granting(workflow: str) -> str:
    """The Workflow with its one Agent step granted `~/tools`."""
    return workflow.replace("steps:\n", GRANT).replace("    changes_files: false\n", STEP)


@pytest.fixture
def home(claude: Path, tmp_path: Path) -> Path:
    """The home of the stand-in Agent's tests, with a harmless `tools` directory and a key."""
    home = tmp_path / "home"
    (home / "tools").mkdir(parents=True)
    (home / ".ssh").mkdir()
    return home


def turn_bad(home: Path) -> None:
    (home / "tools").rmdir()
    (home / "tools").symlink_to(home / ".ssh")


def entry_of(client: TestClient, tmp_path: Path, workflows: Path, path: str) -> dict:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", GATE_ONLY, path=path)
    [entry] = listed(client, task["id"])
    return entry


@pytest.mark.parametrize(
    "path",
    ["~/.ssh", "~/.ssh/id_ed25519", "~", "~/.claude.json", "~/.claude/plugins", "bin", "/opt/*"],
)
def test_a_refused_path_in_a_grant_no_step_uses_makes_the_file_unusable_and_is_named(
    client: TestClient, tmp_path: Path, workflows: Path, home: Path, path: str
) -> None:
    entry = entry_of(client, tmp_path, workflows, path)

    assert entry["usable"] is False
    assert f"Grant 'tools' may not read {path!r}" in entry["unusable_reason"]
    [overview] = client.get("/api/workflows").json()
    assert overview["unusable_reason"] == entry["unusable_reason"]


@pytest.mark.parametrize("path", ["~/.local/bin", "~/.claude/skills", "~/tools"])
def test_a_path_that_exposes_no_credentials_leaves_the_file_usable(
    client: TestClient, tmp_path: Path, workflows: Path, home: Path, path: str
) -> None:
    entry = entry_of(client, tmp_path, workflows, path)

    assert entry["usable"] is True, entry["unusable_reason"]


def test_a_file_with_a_refused_path_cannot_be_dispatched(
    client: TestClient, tmp_path: Path, workflows: Path, home: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", GATE_ONLY, path="~/.ssh")

    response = dispatch(client, task["id"], "flow")

    assert response.status_code == 409, response.text
    assert "~/.ssh" in response.json()["message"]


def test_a_file_with_a_refused_path_has_no_live_trigger(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path, home: Path
) -> None:
    project = synced_project(client, github, tmp_path, 1)
    text = GATE_ONLY.replace("steps:", "trigger: {{label: needs-triage}}\nsteps:")
    write_workflow(workflows, "flow", text, path="~/.ssh")
    task = task_of(client, project, 1)

    add(client, task["id"], "needs-triage")
    assert runs_of(client, project) == []

    # With a path that is not refused the same file does fire.
    write_workflow(workflows, "flow", text, path="~/.local/bin")
    client.delete(f"/api/tasks/{task['id']}/labels", params={"name": "needs-triage"})
    add(client, task["id"], "needs-triage")
    assert [r["workflow_id"] for r in runs_of(client, project)] == ["flow"]


@pytest.mark.file_database
def test_the_database_the_app_runs_with_is_protected(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = entry_of(client, tmp_path, workflows, str(tmp_path / "cdeck.db-wal"))

    assert entry["usable"] is False


@pytest.fixture
def default_app(tmp_path: Path, github: FakeGitHub) -> Iterator[TestClient]:
    """The app with the runtime directories it has when run, unlike the `client` fixture."""
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    app = create_app(settings, github=github, session_host=FakeSessionHost())
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("path", ["/tmp/toolchain", "/run/user"])
def test_the_app_protects_the_runtime_directories(
    default_app: TestClient, tmp_path: Path, workflows: Path, path: str
) -> None:
    entry = entry_of(default_app, tmp_path, workflows, path)

    assert entry["usable"] is False


# --- when an Agent step starts ----------------------------------------------------------------


def assert_refused_before_the_agent(run: dict, attempts: int = 0) -> None:
    assert run["state"] == "failed"
    step = run["steps"][-1]
    assert (step["state"], step["failure_reason"]) == ("failed", "read_path_refused")
    assert "Grant 'tools' may not read '~/tools'" in step["failure_message"]
    assert len(step["attempts"]) == attempts
    assert not any(a["state"] == "running" for a in step["attempts"])


def test_a_step_with_an_allowed_grant_runs(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, home: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", granting(TRIAGE_LOCAL), projects="mine")
    task = make_task(client, project["id"])
    succeeds(claude)

    done = finished(client, dispatched(client, task["id"], "triage")["id"])

    assert done["state"] == "completed", done


def test_a_path_that_turns_bad_before_the_step_is_reached_fails_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, home: Path
) -> None:
    gate = "steps:\n  - {{id: ask, type: gate, message: Go, answers: [go]}}\n"
    project = make_project(client, tmp_path, "mine")
    write_workflow(
        workflows, "triage", granting(TRIAGE_LOCAL).replace("steps:\n", gate), projects="mine"
    )
    task = make_task(client, project["id"])
    run = dispatched(client, task["id"], "triage")
    turn_bad(home)

    response = client.post(f"/api/runs/{run['id']}/answer", json={"answer": "go"})

    assert response.status_code == 200, response.text
    assert_refused_before_the_agent(get_run(client, run["id"]))
    assert stand_in_claude.calls(claude) == []


def test_a_path_that_turns_bad_while_the_step_is_queued_fails_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, home: Path, session_host
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", granting(TRIAGE_LOCAL), projects="mine")
    task = make_task(client, project["id"])
    started(client, task["id"])
    run = dispatched(client, task["id"], "triage")
    assert run["state"] == "queued"
    turn_bad(home)
    session_host.end(task["id"])

    client.app.state.runs.look()

    assert_refused_before_the_agent(get_run(client, run["id"]))
    assert stand_in_claude.calls(claude) == []


def test_a_path_that_turned_bad_fails_a_retry(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, home: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", granting(FAILS_ON), projects="mine")
    task = make_task(client, project["id"])
    succeeds(claude)
    done = finished(client, dispatched(client, task["id"], "triage")["id"])
    assert done["steps"][0]["failure_reason"] == "fails_on"
    turn_bad(home)

    response = retry(client, done["id"])

    assert response.status_code == 200, response.text
    assert_refused_before_the_agent(response.json(), attempts=1)
    assert len(stand_in_claude.calls(claude)) == 1
