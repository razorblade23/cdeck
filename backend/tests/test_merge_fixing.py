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
from run_helpers import GOOD_OUTPUT, attempt_directory, dispatched, get_run, retry_run
from test_combine_steps import ended, step_of
from test_file_changing_steps import BUILD
from test_join_steps import settle
from test_merge_steps import BUILD_GATE_MERGE, Scene, kinds, run_of, task_of
from test_merge_waiting import (  # noqa: F401
    Clock,
    app_clock,
    clock,
    look,
    number_of,
    the_step,
    waits,
)
from test_post_step_checks import accept
from test_queue_order import ranked, task_of_kind
from test_sync import REPO
from track_helpers import NO_LONGER, lanes, no_longer
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.github import Checks, FailedCheck
from cdeck.workflows import records

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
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
    records.write_steering(attempt_directory(scene.run), "late", "Keep the CLI.")
    waits(scene, github)
    before = len(stand_in_claude.calls(claude))
    fail_the_checks(scene, clock, claude)

    ended(client, scene.run["id"])

    [call] = stand_in_claude.calls(claude)[before:]
    text = " ".join(str(part) for part in call.values())
    assert "What the user said during this Run" in text
    assert "Steering (step build): Keep the CLI." in text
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


def test_the_fix_attempt_waits_for_a_queued_run_of_higher_priority(
    clock: Clock,
    scene: Scene,
    github: FakeGitHub,
    claude: Path,
    client: TestClient,
    workflows: Path,
    tmp_path: Path,
) -> None:
    waits(scene, github)
    ranked(client, scene.project["id"])
    write_workflow(workflows, "mend", BUILD, projects=scene.project["name"])
    runs = client.app.state.runs
    runs._agent_step_limit = 0
    high = dispatched(client, task_of_kind(client, scene.project["id"], "repair"), "mend")
    fail_the_checks(scene, clock, claude)
    deadline = time.monotonic() + 30
    while get_run(client, scene.run["id"])["state"] != "queued":
        look(client)
        assert time.monotonic() < deadline
    held = tmp_path / "high"  # the higher Run keeps the place until this is there
    stand_in_claude.script(
        claude,
        wait_for=str(held),
        lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
    )

    runs._agent_step_limit = 1
    look(client)

    assert get_run(client, high["id"])["state"] == "running"
    waiting = get_run(client, scene.run["id"])
    assert (waiting["state"], waiting["queued_for"]) == ("queued", "cap")
    assert step_of(waiting, "merge")["attempts"] == []

    held.touch()
    deadline = time.monotonic() + 30
    while not step_of(get_run(client, scene.run["id"]), "merge")["attempts"]:
        look(client)
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert get_run(client, high["id"])["state"] == "completed"


def actions_check(name: str, job: str) -> FailedCheck:
    return FailedCheck(name, f"https://github.com/o/a/actions/runs/1/job/{job}", "Run tests", job)


def fix_prompt_for(
    scene: Scene, clock: Clock, claude: Path, client: TestClient, failed: tuple[FailedCheck, ...]
) -> str:
    waits(scene, scene.github)
    before = len(stand_in_claude.calls(claude))
    step = the_step(scene.client, scene)
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(FIXED)])
    scene.github.set_checks(REPO, step["output"]["head"], Checks("failed", failed))
    clock.advance(seconds=16)
    ended(client, scene.run["id"])
    [call] = stand_in_claude.calls(claude)[before:]
    return " ".join(str(part) for part in call.values())


def test_the_fix_prompt_has_the_last_200_lines_of_a_failing_actions_job_and_fixes_have_none(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    github.set_job_log(REPO, "7", "\n".join(f"line {n}" for n in range(1, 301)))

    text = fix_prompt_for(scene, clock, claude, client, (actions_check("ci / test", "7"),))

    assert "line 300" in text and "line 101" in text
    assert "line 100\n" not in text and "line 100 " not in text
    assert (REPO, "7") in github.job_log_reads
    merge = step_of(get_run(client, scene.run["id"]), "merge")
    for entry in merge["output"].get("fixes", []):
        assert "line 300" not in str(entry) and "job" not in str(entry["checks"])


def test_excerpts_keep_to_the_cap_and_every_check_is_still_named(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    for job in ("1", "2", "3"):
        github.set_job_log(REPO, job, "\n".join(f"{job}-{n} " + "x" * 90 for n in range(200)))
    failed = tuple(actions_check(f"job {n}", n) for n in ("1", "2", "3"))

    text = fix_prompt_for(scene, clock, claude, client, failed)

    assert all(f"job {n}" in text for n in ("1", "2", "3"))
    assert "1-199 " in text and "2-199 " in text
    assert "3-199 " not in text  # 20 KB is spent by the first two
    assert "1-0 " in text and "2-0 " not in text  # the second is cut to what the cap leaves


def test_a_non_actions_check_has_no_excerpt_and_an_unreadable_log_does_not_stop_the_round(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    github.job_log_failure = "GitHub did not answer within 30 s."
    failed = (FailedCheck("external", "https://ci.example/9"), actions_check("ci / test", "5"))

    text = fix_prompt_for(scene, clock, claude, client, failed)

    assert "external" in text and "https://ci.example/9" in text and "ci / test" in text
    assert github.job_log_reads == [(REPO, "5")]
    assert "The end of the log" not in text
    assert step_of(get_run(client, scene.run["id"]), "merge")["attempts"]


def fix_that_changes_a_tag(scene: Scene, clock: Clock, claude: Path, tmp_path: Path) -> dict:
    """The checks fail, the Agent commits a fix, and a tag changes meanwhile: the failed step."""
    gate = tmp_path / "gate"
    step = the_step(scene.client, scene)
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(FIXED)],
        wait_for=str(gate),
    )
    scene.github.set_checks(REPO, step["output"]["head"], FAILED)
    scene.git.agent_commits = True
    clock.advance(seconds=16)
    deadline = time.monotonic() + 10
    while len(stand_in_claude.calls(claude)) < 2:  # the build step called it once
        scene.client.app.state.runs.look()  # which starts the round's Attempt
        assert time.monotonic() < deadline, "the Attempt did not start"
        time.sleep(0.02)
    scene.git.move_tag(tmp_path / "repository")
    gate.touch()
    done = ended(scene.client, scene.run["id"])
    scene.git.agent_commits = False
    return step_of(done, "merge")


def test_accept_takes_a_fix_that_failed_only_on_changed_tags_pushes_it_and_merges(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, tmp_path: Path
) -> None:
    waits(scene, github)
    first_head = scene.head
    pushes = len(scene.git.pushed)

    merge = fix_that_changes_a_tag(scene, clock, claude, tmp_path)

    assert merge["failure_reason"] == "refs_changed"
    assert merge["can_accept"] is True
    assert len(scene.git.pushed) == pushes  # the fix is pushed only once you Accept
    assert accept(scene.client, scene.run["id"]).status_code == 200

    step = until_step(scene, lambda s: s["output"] and s["output"].get("head") != first_head)
    fixed_head = pushed_fix(scene, step)
    assert step["state"] == "running" and step["accepted"] is True
    assert len(scene.git.pushed) == pushes + 1
    github.set_checks(REPO, fixed_head, Checks("passed"))
    clock.advance(seconds=61)
    done = ended(scene.client, scene.run["id"])

    assert done["state"] == "completed", done
    merged = step_of(done, "merge")
    assert [f["commit"] for f in merged["output"]["fixes"]] == [fixed_head]
    assert kinds(github).count("merge") == 1
    assert [a["state"] for a in merged["attempts"]] == ["succeeded"]


def test_accept_is_not_offered_for_a_fix_that_failed_for_another_reason(
    clock: Clock, scene: Scene, github: FakeGitHub, claude: Path, client: TestClient
) -> None:
    waits(scene, github)
    fail_the_checks(scene, clock, claude)  # fixed, it says, but nothing committed

    done = ended(client, scene.run["id"])

    merge = step_of(done, "merge")
    assert (merge["failure_reason"], merge["can_accept"]) == ("merge_check_failed", False)
    assert accept(client, scene.run["id"]).json()["reason"] == "accept_not_offered"


def test_a_retry_runs_the_rounds_again_from_the_full_count_and_keeps_the_pushed_commits(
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
    failed = step_of(ended(scene.client, scene.run["id"]), "merge")
    assert failed["failure_reason"] == "merge_check_failed"

    assert retry_run(scene.client, scene.run["id"]).status_code == 200
    again = until_step(scene, lambda s: s["state"] == "running" and s["output"] is not None)
    assert again["output"]["fixes"] == []
    assert again["output"]["head"] == fixed_head  # the commit already pushed stays
    stand_in_claude.script(claude, lines=[stand_in_claude.init(), stand_in_claude.result(FIXED)])
    git.agent_commits = True
    clock.advance(seconds=16)
    second = until_step(scene, lambda s: s["output"] and s["output"].get("head") != fixed_head)
    git.agent_commits = False

    assert len(second["output"]["fixes"]) == 1
    assert len(second["attempts"]) == 2


@pytest.mark.parametrize("how", NO_LONGER)
def test_a_track_that_stops_allowing_it_during_a_fixing_round_pushes_and_merges_nothing(
    clock: Clock,
    scene: Scene,
    github: FakeGitHub,
    git: FakeGit,
    claude: Path,
    client: TestClient,
    how: str,
) -> None:
    lanes(client, scene.project["id"])
    waits(scene, github)
    pushes = len(git.pushed)
    fail_the_checks(scene, clock, claude)
    git.agent_commits = True
    until_step(scene, lambda s: s["attempts"])
    no_longer(client, scene.project["id"], how)

    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    step = step_of(done, "merge")
    assert step["state"] == "skipped", step
    assert "Track" in step["skip_reason"]
    assert "merge" not in kinds(github) and len(git.pushed) == pushes
