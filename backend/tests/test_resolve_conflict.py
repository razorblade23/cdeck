# ruff: noqa: F811  (the `clock` fixture is imported, and the tests take it by name)
"""Let an Agent resolve it (ADR-0068): the Run you ask for where Merge is refused for a Conflict,
through the HTTP API with the fake GitHub, the stand-in Agent and a clock the test moves, against
real git. The Project's files are in no folders this repository has.
"""

import time
from pathlib import Path

import pytest
import stand_in_claude
from git_repository import git as run_git
from run_helpers import get_run
from test_combine_steps import step_of
from test_merge_resolving import (  # noqa: F401
    VERIFIED,
    Resolving,
    git,
    no_user_config,
    resolves,
    scene,
)
from test_merge_steps import kinds, task_of
from test_merge_waiting import app_clock, clock  # noqa: F401
from test_run_notifications import sent
from test_web_push import register

from cdeck.git import GitCli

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
    return ran(scene, answer.json()["run_id"])


def ran(scene: Resolving, run_id: int) -> dict:
    deadline = time.monotonic() + 60
    while True:
        scene.client.app.state.runs.look()
        run = get_run(scene.client, run_id)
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
