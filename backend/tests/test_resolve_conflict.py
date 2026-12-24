# ruff: noqa: F811  (the `clock` fixture is imported, and the tests take it by name)
"""Let an Agent resolve it (ADR-0068): the Run you ask for where Merge is refused for a Conflict,
through the HTTP API with the fake GitHub, the stand-in Agent and a clock the test moves, against
real git. The Project's files are in no folders this repository has.
"""

import shutil
import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from git_repository import GitRepositories
from git_repository import git as run_git
from run_helpers import dispatched, get_run
from test_combine_steps import step_of
from test_merge_resolving import (  # noqa: F401
    VERIFIED,
    Resolving,
    builds,
    commit_files,
    flow,
    git,
    no_user_config,
    resolves,
    scene,
)
from test_merge_steps import kinds, task_of
from test_merge_waiting import app_clock, clock  # noqa: F401
from test_projects import make_project
from test_run_notifications import sent
from test_start import started
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow
from worktree_helpers import updated

pytestmark = [pytest.mark.heavy, pytest.mark.parallel_sessions()]

PLAIN = "    resolve: {}\n"


def conflicting(scene: Resolving, block: str = VERIFIED, *resolving: dict, **more) -> str:
    """A Task with a finished Run whose branch the default branch then conflicts with: the
    branch's commit.
    """
    scene.begin(block, *resolving, **more)
    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200
    ours = scene.head
    scene.land({"a.txt": "theirs\n"})
    return ours


def assessment(scene: Resolving) -> dict:
    found = scene.client.get(f"/api/tasks/{scene.task['id']}/merge")
    assert found.status_code == 200, found.text
    return found.json()


def press(scene: Resolving, **more):
    return scene.client.post(f"/api/tasks/{scene.task['id']}/merge/resolve", **more)


def resolved_run(scene: Resolving) -> dict:
    """Press, and the Run as it ends."""
    answer = press(scene)
    assert answer.status_code == 201, answer.text
    return ran_by(scene.client, answer.json()["run_id"])


def ran_by(client: TestClient, run_id: int) -> dict:
    """The Run once it has ended, the observer having looked as often as it takes."""
    deadline = time.monotonic() + 60
    while True:
        client.app.state.runs.look()
        run = get_run(client, run_id)
        if run["state"] in ("completed", "failed", "cancelled"):
            return run
        assert time.monotonic() < deadline, f"The Run did not end: {run}"
        time.sleep(0.05)


def step(run: dict) -> dict:
    return step_of(run, "cdeck:resolve")


def test_an_agent_resolves_the_conflict_and_the_merge_is_left_to_you(
    scene: Resolving, push_sender, claude: Path
) -> None:
    ours = conflicting(scene, VERIFIED, resolves())
    register(scene.client)
    before = assessment(scene)
    assert before["resolve"] == {"offered": True, "reason": None, "message": None}
    assert "Let an Agent resolve it" in before["refusal"]
    assert before["resolution_tested"] is None

    done = resolved_run(scene)

    assert done["state"] == "completed", done
    assert done["workflow_name"] == "Resolve the Conflict"
    head = scene.head
    assert scene.parents(head)[0] == ours and scene.held(head, "a.txt") == "both"
    assert scene.pushed is None and "merge" not in kinds(scene.github)
    [resolved] = step(done)["output"]["resolved"]
    assert resolved == {
        "files": ["a.txt"],
        "other_files": [],
        "merge_commit": head,
        "tested": "verify",
    }
    [shown] = step(done)["resolutions"]["resolutions"]
    assert shown["files"][0]["reason"] == "kept both sides of a.txt"
    assert done["reached_file_changing_step"] is True
    after = assessment(scene)
    assert (after["resolve"], after["refusal"], after["resolution_tested"]) == (None, None, True)
    assert task_of(scene.client, scene.task)["column"] != "done"
    assert "nothing is merged yet" in str(sent(push_sender)[-1])


# --- its settings ------------------------------------------------------------------------------

CHOSEN = """\
    resolve:
      rounds: 1
      model: claude-haiku-4-5
      grants: [web]
      verify:
        commands:
          - run: grep -q both a.txt
"""


def add_grants(text: str) -> str:
    return text.replace("steps:\n", "grants:\n  web:\n    domains: [example.com]\nsteps:\n", 1)


def test_the_settings_are_those_of_the_latest_run_that_has_a_resolve_block(
    scene: Resolving, workflows: Path, claude: Path
) -> None:
    """A later Run with no block is passed over, and the file may have changed since."""
    scene.begin(CHOSEN.replace("      grants: [web]\n", ""), resolves())
    ours = scene.head
    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200
    write_workflow(workflows, "bare", flow(""))
    later = dispatched(scene.client, scene.task["id"], "bare")
    assert scene.client.post(f"/api/runs/{later['id']}/cancel").status_code == 200
    write_workflow(workflows, "flow", flow(""))
    scene.land({"a.txt": "theirs\n"})
    stand_in_claude.script(claude, **resolves())

    done = resolved_run(scene)

    [attempt] = step(done)["attempts"]
    assert attempt["verification"]["passed"] is True
    assert scene.parents(scene.head)[0] == ours
    assert "claude-haiku-4-5" in stand_in_claude.calls(claude)[-1]["argv"]


def test_without_a_block_the_defaults_apply_with_no_verify_commands_and_nothing_is_tested(
    scene: Resolving, push_sender, claude: Path
) -> None:
    conflicting(scene, "", resolves())
    register(scene.client)

    done = resolved_run(scene)

    assert done["state"] == "completed", done
    [resolved] = step(done)["output"]["resolved"]
    assert resolved["tested"] is None
    [attempt] = step(done)["attempts"]
    assert attempt["verification"] is None
    assert assessment(scene)["resolution_tested"] is False
    assert "Nothing tested the Resolution" in str(sent(push_sender)[-1])


def test_the_runs_grants_are_those_the_earlier_run_held(
    scene: Resolving, workflows: Path, claude: Path
) -> None:
    write_workflow(workflows, "granted", add_grants(flow(CHOSEN)))
    scene.begin(VERIFIED)
    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200
    stand_in_claude.script(claude, **builds({"b.txt": "ours\n"}))
    granted = dispatched(scene.client, scene.task["id"], "granted")
    assert scene.client.post(f"/api/runs/{granted['id']}/cancel").status_code == 200
    scene.land({"a.txt": "theirs\n"})
    stand_in_claude.script(claude, **resolves())

    done = resolved_run(scene)

    assert done["state"] == "completed", done
    assert "example.com" in str(stand_in_claude.sandboxed(claude)[-1])


# --- the branches it works for -----------------------------------------------------------------


def test_a_branch_of_a_session_in_a_project_with_no_github_repo(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, claude: Path
) -> None:
    """The Project works in a linked worktree on another branch than the main checkout's, which is
    what a Local merge goes into and so what is merged in: a new Worktree would start elsewhere.
    """
    main = tmp_path / "library"
    GitRepositories().make_repository(main)
    commit_files(main, {"chapters/one.md": "one\n"}, "base")
    drafts = tmp_path / "drafts"
    run_git(main, "worktree", "add", "--quiet", "-b", "drafts", str(drafts))
    project = make_project(client, drafts, name="book")
    updated(client, project["id"], parallel_sessions=True)
    task = make_task(client, project["id"], "Rewrite chapter one")
    started(client, task["id"])
    worktree = Path(task_of(client, task)["worktree_path"])
    commit_files(worktree, {"chapters/one.md": "mine\n"}, "mine")
    ours = run_git(worktree, "rev-parse", "HEAD")
    session_host.end(task["id"])
    commit_files(main, {"chapters/one.md": "theirs\n"}, "theirs")
    theirs = run_git(main, "rev-parse", "HEAD")
    stand_in_claude.script(claude, **resolves("chapters/one.md"))

    answer = client.post(f"/api/tasks/{task['id']}/merge/resolve")

    assert answer.status_code == 201, answer.text
    done = ran_by(client, answer.json()["run_id"])
    assert done["state"] == "completed", done
    assert run_git(worktree, "rev-list", "--parents", "-n1", "HEAD").split()[1:] == [ours, theirs]
    assert run_git(main, "rev-parse", "HEAD") == theirs
    found = client.get(f"/api/tasks/{task['id']}/merge").json()
    assert (found["resolution_tested"], found["refusal"]) == (False, None)
    merged = client.post(f"/api/tasks/{task['id']}/merge", json={"expected_head": found["head"]})
    assert merged.status_code == 200, merged.text
    assert (main / "chapters/one.md").read_text() == "both\n"


# --- refusals ----------------------------------------------------------------------------------


def refused(scene: Resolving, reason: str, *, status: int = 409, **more) -> str:
    """The press is refused for this reason and begins nothing; its words."""
    runs = len(scene.client.get(f"/api/tasks/{scene.task['id']}/runs").json())
    answer = press(scene, **more)
    assert answer.status_code == status, answer.text
    assert answer.json()["reason"] == reason, answer.text
    assert len(scene.client.get(f"/api/tasks/{scene.task['id']}/runs").json()) == runs
    return answer.json()["message"]


def not_offered(scene: Resolving, reason: str) -> None:
    offer = assessment(scene)["resolve"]
    assert (offer["offered"], offer["reason"]) == (False, reason), offer
    assert offer["message"] == refused(scene, reason)


def test_an_agent_is_refused(scene: Resolving) -> None:
    conflicting(scene)

    refused(scene, "agent_forbidden", status=403, headers={"X-Cdeck-Author": "agent"})


def test_a_live_session_is_refused(scene: Resolving, session_host: FakeSessionHost) -> None:
    conflicting(scene)
    started(scene.client, scene.task["id"])

    not_offered(scene, "live_session")

    assert "Let an Agent" not in assessment(scene)["refusal"]
    session_host.end(scene.task["id"])
    assert assessment(scene)["resolve"]["offered"] is True


def test_an_unfinished_run_is_refused(scene: Resolving) -> None:
    scene.begin()
    scene.land({"a.txt": "theirs\n"})

    assert "unfinished Run" in assessment(scene)["refusal"]
    refused(scene, "run_unfinished")


@pytest.mark.parametrize("file", ["a.txt", "notes.txt"])
def test_uncommitted_and_untracked_files_are_refused(scene: Resolving, file: str) -> None:
    conflicting(scene)
    (scene.worktree / file).write_text("half done\n")

    not_offered(scene, "worktree_dirty")

    assert (scene.worktree / file).read_text() == "half done\n"


def test_a_branch_with_no_conflict_is_refused(scene: Resolving) -> None:
    scene.begin()
    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200

    assert assessment(scene)["resolve"] is None
    refused(scene, "no_conflict")


@pytest.mark.parametrize("path", [".claude/settings.json", ".github/workflows/ci.yml"])
def test_a_conflict_in_a_file_only_you_may_resolve_is_refused(scene: Resolving, path: str) -> None:
    scene.begin(base={path: "base\n"}, build={path: "ours\n"})
    assert scene.client.post(f"/api/runs/{scene.run['id']}/cancel").status_code == 200
    scene.land({path: "theirs\n"})

    not_offered(scene, "conflict_only_yours")

    assert path in assessment(scene)["resolve"]["message"]


def test_with_parallel_sessions_off_it_is_refused(scene: Resolving) -> None:
    conflicting(scene)
    updated(scene.client, scene.project["id"], parallel_sessions=False)

    not_offered(scene, "parallel_sessions_off")


def test_a_worktree_that_is_gone_is_refused(scene: Resolving) -> None:
    conflicting(scene)
    shutil.rmtree(scene.worktree)

    refused(scene, "resolve_unavailable")
