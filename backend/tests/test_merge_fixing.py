# ruff: noqa: F811  (the `clock` fixture is imported, and the tests take it by name)
"""A Merge step with `fix_checks` runs an Agent Attempt on a failed check, pushes what it commits
and merges that commit (ADR-0048): through the HTTP API with the fake GitHub, the fake git,
`stand_in_claude` and a clock the test moves.
"""

import time
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import get_run
from test_combine_steps import ended, step_of
from test_join_steps import settle
from test_merge_steps import BUILD_GATE_MERGE, Scene, kinds, run_of, task_of
from test_merge_waiting import Clock, clock, look, number_of, the_step, waits  # noqa: F401
from test_sync import REPO
from worktree_helpers import updated

from cdeck.github import Checks, FailedCheck

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("agent_commits"),
]

FAILED = Checks("failed", (FailedCheck("ci / test", "https://ci.example/1", "Run tests"),))
FIXED = {"outcome": "fixed", "summary": "Fixed the failing test.", "reason": "", "questions": ""}
CANNOT = {
    "outcome": "cannot_fix",
    "summary": "",
    "reason": "It needs a secret.",
    "questions": "",
}


def made_scene(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
    block: str,
) -> Scene:
    updated(client, project["id"], merge_without_you=True)
    github.add_repo(REPO)
    task, run = run_of(client, project, workflows, claude, BUILD_GATE_MERGE + block)
    run = settle(client, run["id"], "at_gate")
    return Scene(client, git, github, project, task, run)


@pytest.fixture
def scene(client, git, github, project, workflows, claude) -> Scene:
    return made_scene(client, git, github, project, workflows, claude, "    fix_checks: {}\n")


@pytest.fixture
def one_round(client, git, github, project, workflows, claude) -> Scene:
    block = "    fix_checks: {rounds: 1}\n"
    return made_scene(client, git, github, project, workflows, claude, block)


@pytest.fixture
def without_block(client, git, github, project, workflows, claude) -> Scene:
    return made_scene(client, git, github, project, workflows, claude, "")


def until_step(scene: Scene, check) -> dict:
    deadline = time.monotonic() + 60
    while True:
        scene.client.app.state.runs.look()
        run = get_run(scene.client, scene.run["id"])
        step = step_of(run, "merge")
        if check(step) or run["state"] in ("completed", "failed", "cancelled"):
            return step
        assert time.monotonic() < deadline, f"It did not happen: {step}"
        time.sleep(0.05)


def fail_the_checks(scene: Scene, clock: Clock, claude: Path, said: dict = FIXED) -> None:
    """The checks of the commit the step waits on fail, and the Agent is to say this."""
    step = the_step(scene.client, scene)
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(said)])
    scene.github.set_checks(REPO, step["output"]["head"], FAILED)
    clock.advance(seconds=16)


def pushed_fix(scene: Scene, step: dict) -> str:
    """Show the Pull request at the commit the round pushed, as GitHub would."""
    head = step["output"]["head"]
    scene.github.open_pull_request_on(REPO, scene.branch, number_of(step), head=head)
    return head


def test_a_fix_commit_whose_checks_pass_is_merged_and_the_run_page_shows_the_attempt(
    clock: Clock, scene: Scene, github: FakeGitHub, git: FakeGit, claude: Path, client: TestClient
) -> None:
    first = waits(scene, github)
    first_head = scene.head
    fail_the_checks(scene, clock, claude)
    git.agent_commits = True

    step = until_step(scene, lambda s: s["output"] and s["output"].get("head") != first_head)
    git.agent_commits = False
    fixed_head = pushed_fix(scene, step)
    assert step["state"] == "running", step
    assert fixed_head == scene.head != first_head
    assert (scene.worktree, scene.branch) in git.pushed
    assert "merge" not in kinds(github)
    github.set_checks(REPO, fixed_head, Checks("passed"))
    clock.advance(seconds=61)

    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    merged = step_of(done, "merge")
    assert merged["output"]["head"] == fixed_head
    assert merged["output"]["fixes"] == [
        {
            "checks": [{"name": "ci / test", "step": "Run tests", "url": "https://ci.example/1"}],
            "commit": fixed_head,
            "summary": "Fixed the failing test.",
        }
    ]
    assert kinds(github).count("merge") == 1
    assert kinds(github).count("create_ready_pull_request") == 1  # no second Pull request
    [attempt] = merged["attempts"]
    assert attempt["state"] == "succeeded"
    assert attempt["backend"] is None
    assert attempt["limits"]["minutes"] == 30
    assert attempt["cost_usd"] == 0.0123
    assert task_of(client, scene.task)["column"] == "done"
    assert first["output"].get("fixes") in (None, [])


def test_a_fix_commit_gets_its_own_wait_for_checks_and_none_rule(
    clock: Clock, scene: Scene, github: FakeGitHub, git: FakeGit, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    first_head = scene.head
    fail_the_checks(scene, clock, claude)
    git.agent_commits = True
    step = until_step(scene, lambda s: s["output"] and s["output"].get("head") != first_head)
    git.agent_commits = False
    pushed_fix(scene, step)
    assert step["checks_wait_started_at"] is not None

    clock.advance(seconds=59)  # no check appeared yet on the fix commit: not yet none
    look(client)
    assert the_step(client, scene)["state"] == "running"
    assert "merge" not in kinds(github)
    clock.advance(seconds=15)  # GitHub is asked no oftener than every 15 seconds
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1


def test_checks_that_still_fail_after_the_last_round_fail_the_step(
    clock: Clock, one_round: Scene, github: FakeGitHub, git: FakeGit, claude: Path
) -> None:
    scene = one_round
    waits(scene, github)
    first_head = scene.head
    fail_the_checks(scene, clock, claude)
    git.agent_commits = True
    step = until_step(scene, lambda s: s["output"] and s["output"].get("head") != first_head)
    git.agent_commits = False
    fixed_head = pushed_fix(scene, step)
    github.set_checks(REPO, fixed_head, FAILED)
    clock.advance(seconds=16)

    done = ended(scene.client, scene.run["id"])

    merge = step_of(done, "merge")
    assert (done["state"], merge["failure_reason"]) == ("failed", "merge_check_failed")
    assert "ci / test (Run tests): https://ci.example/1" in merge["failure_message"]
    assert len(merge["attempts"]) == 1
    assert "merge" not in kinds(github)


def test_an_attempt_that_leaves_no_new_commit_fails_the_step_at_once(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    fail_the_checks(scene, clock, claude)  # the Agent says it fixed it, but commits nothing

    done = ended(client, scene.run["id"])

    merge = step_of(done, "merge")
    assert (done["state"], merge["failure_reason"]) == ("failed", "merge_check_failed")
    assert "ci / test" in merge["failure_message"]
    assert len(merge["attempts"]) == 1
    assert merge["output"]["fixes"] == []
    assert "merge" not in kinds(github)


def test_an_agent_that_says_it_cannot_fix_fails_the_step_with_its_reason(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    fail_the_checks(scene, clock, claude, CANNOT)

    done = ended(client, scene.run["id"])

    merge = step_of(done, "merge")
    assert merge["failure_reason"] == "merge_check_failed"
    assert "It needs a secret." in merge["failure_message"]


def commit_with(
    git: FakeGit, monkeypatch: pytest.MonkeyPatch, worktree: str, files: dict[str, bytes]
) -> None:
    """The Agent's commit holds these files, written and committed, as the fake git has no Agent
    to do it.
    """
    made = git._new_commit

    def new_commit() -> str:
        commit = made()
        git._files[commit] = files
        for path, content in files.items():
            (Path(worktree) / path).parent.mkdir(parents=True, exist_ok=True)
            (Path(worktree) / path).write_bytes(content)
        return commit

    monkeypatch.setattr(git, "_new_commit", new_commit)
    git.agent_commits = True


def test_a_fix_that_changes_the_github_folder_fails_the_step_and_pushes_nothing(
    clock: Clock,
    scene: Scene,
    github: FakeGitHub,
    git: FakeGit,
    claude: Path,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits(scene, github)
    pushed = len(git.pushed)
    commit_with(git, monkeypatch, scene.worktree, {".github/workflows/ci.yml": b"on: push"})
    fail_the_checks(scene, clock, claude)

    done = ended(client, scene.run["id"])

    merge = step_of(done, "merge")
    assert (done["state"], merge["failure_reason"]) == ("failed", "merge_github_changes")
    assert ".github/workflows/ci.yml" in merge["failure_message"]
    assert len(git.pushed) == pushed
    assert len(merge["attempts"]) == 1
    assert "merge" not in kinds(github)


def test_a_fix_that_leaves_the_worktree_dirty_fails_the_step_and_pushes_nothing(
    clock: Clock, scene: Scene, github: FakeGitHub, git: FakeGit, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    pushed = len(git.pushed)
    (Path(scene.worktree) / "stray.txt").write_text("not committed")
    git.agent_commits = True
    fail_the_checks(scene, clock, claude)

    done = ended(client, scene.run["id"])

    merge = step_of(done, "merge")
    assert (done["state"], merge["failure_reason"]) == ("failed", "merge_worktree_dirty")
    assert len(git.pushed) == pushed
    assert len(merge["attempts"]) == 1
    assert "merge" not in kinds(github)


def test_an_agent_that_gives_up_has_its_summary_in_the_failure(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    said = {
        "outcome": "cannot_fix",
        "summary": "The test needs a live server.",
        "reason": "No.",
        "questions": "",
    }
    fail_the_checks(scene, clock, claude, said)

    merge = step_of(ended(client, scene.run["id"]), "merge")

    assert merge["failure_reason"] == "merge_check_failed"
    assert "The test needs a live server." in merge["failure_message"]


def test_an_agent_that_asks_fails_the_step_with_no_gate_and_no_further_round(
    clock: Clock, scene: Scene, github: FakeGitHub, git: FakeGit, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    pushed = len(git.pushed)
    asked = {
        "outcome": "asking",
        "summary": "Two tests fail for different reasons.",
        "reason": "",
        "questions": "Which one first?",
    }
    fail_the_checks(scene, clock, claude, asked)

    done = ended(client, scene.run["id"])

    merge = step_of(done, "merge")
    assert (done["state"], merge["failure_reason"]) == ("failed", "merge_check_failed")
    assert "Two tests fail for different reasons." in merge["failure_message"]
    assert "Which one first?" in merge["failure_message"]
    assert len(merge["attempts"]) == 1
    assert len(git.pushed) == pushed
    assert "merge" not in kinds(github)


def test_a_workflow_without_the_block_fails_at_the_first_failed_check_with_no_attempt(
    clock: Clock, without_block: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    scene = without_block
    waits(scene, github)
    github.set_checks(REPO, scene.head, FAILED)
    clock.advance(seconds=16)

    done = ended(client, scene.run["id"])

    merge = step_of(done, "merge")
    assert (done["state"], merge["failure_reason"]) == ("failed", "merge_check_failed")
    assert merge["attempts"] == []
    assert len(stand_in_claude.calls(claude)) == 1  # the build step's


def test_a_timeout_does_not_start_a_round(
    clock: Clock, scene: Scene, github: FakeGitHub, client: TestClient
) -> None:
    waits(scene, github)
    clock.advance(minutes=61)

    done = ended(client, scene.run["id"])

    merge = step_of(done, "merge")
    assert merge["failure_reason"] == "merge_checks_timeout"
    assert merge["attempts"] == []


def test_the_fix_attempt_is_told_the_failing_checks_and_not_to_ask(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    before = len(stand_in_claude.calls(claude))
    fail_the_checks(scene, clock, claude)

    ended(client, scene.run["id"])

    [call] = stand_in_claude.calls(claude)[before:]
    text = " ".join(str(part) for part in call.values())
    assert "ci / test" in text and "Run tests" in text and "https://ci.example/1" in text
    assert "Do not ask questions" in text


def test_the_fix_attempt_waits_for_a_place_and_the_wait_for_checks_takes_none(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    runs = client.app.state.runs
    runs._agent_step_limit = 0  # no place for an Agent step
    look(client)
    assert get_run(client, scene.run["id"])["state"] == "running"  # waiting took none

    fail_the_checks(scene, clock, claude)
    deadline = time.monotonic() + 30
    while get_run(client, scene.run["id"])["state"] != "queued":
        look(client)
        assert time.monotonic() < deadline
    assert get_run(client, scene.run["id"])["queued_for"] == "cap"
    assert step_of(get_run(client, scene.run["id"]), "merge")["attempts"] == []

    runs._agent_step_limit = 1
    deadline = time.monotonic() + 30
    while not step_of(get_run(client, scene.run["id"]), "merge")["attempts"]:
        look(client)
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert len(step_of(get_run(client, scene.run["id"]), "merge")["attempts"]) == 1
