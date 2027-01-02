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
from run_helpers import dispatched, get_run, retry_run
from sqlmodel import Session, col, select
from test_combine_steps import step_of
from test_join_steps import settle
from test_merge_by_hand import came_of
from test_merge_resolving import (  # noqa: F401
    VERIFIED,
    Resolving,
    builds,
    cannot,
    commit_files,
    flow,
    git,
    no_user_config,
    plays,
    resolves,
    scene,
    wait_until,
)
from test_merge_steps import kinds, task_of
from test_merge_waiting import app_clock, clock  # noqa: F401
from test_post_step_checks import accept
from test_projects import make_project
from test_run_notifications import sent
from test_start import started
from test_sync import REPO
from test_tasks import make_task
from test_web_push import register
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.github import Checks
from cdeck.workflows import occupancy
from cdeck.workflows.models import Attempt, StoppingAgent

pytestmark = [
    pytest.mark.heavy,
    pytest.mark.parallel_sessions(),
    pytest.mark.usefixtures("tracks_may_merge"),
]

PLAIN = "    resolve: {}\n"


def cancelled_and_stopped(client: TestClient, run_id: int) -> None:
    """Cancel the Run and wait until its step has stopped, before which the Task takes no other."""
    assert client.post(f"/api/runs/{run_id}/cancel").status_code == 200
    deadline = time.monotonic() + 30
    while True:
        with Session(client.app.state.engine) as db:
            if not any(occupancy.is_stopping(agent) for agent in db.exec(select(StoppingAgent))):
                return
        assert time.monotonic() < deadline, "The cancelled step did not stop"
        time.sleep(0.02)


def conflicting(scene: Resolving, block: str = VERIFIED, *resolving: dict, **more) -> str:
    """A Task with a finished Run whose branch the default branch then conflicts with: the
    branch's commit.
    """
    scene.begin(block, *resolving, **more)
    cancelled_and_stopped(scene.client, scene.run["id"])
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
    cancelled_and_stopped(scene.client, scene.run["id"])
    write_workflow(workflows, "bare", flow(""))
    later = dispatched(scene.client, scene.task["id"], "bare")
    cancelled_and_stopped(scene.client, later["id"])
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
    cancelled_and_stopped(scene.client, scene.run["id"])
    stand_in_claude.script(claude, **builds({"b.txt": "ours\n"}))
    granted = dispatched(scene.client, scene.task["id"], "granted")
    cancelled_and_stopped(scene.client, granted["id"])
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
    pressed = client.post(f"/api/tasks/{task['id']}/merge", json={"expected_head": found["head"]})
    merged = came_of(client, task["id"], pressed)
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
    cancelled_and_stopped(scene.client, scene.run["id"])

    assert assessment(scene)["resolve"] is None
    refused(scene, "no_conflict")


@pytest.mark.parametrize("path", [".claude/settings.json", ".github/workflows/ci.yml"])
def test_a_conflict_in_a_file_only_you_may_resolve_is_refused(scene: Resolving, path: str) -> None:
    scene.begin(base={path: "base\n"}, build={path: "ours\n"})
    cancelled_and_stopped(scene.client, scene.run["id"])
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


# --- rounds, failure, Cancel and Retry ----------------------------------------------------------


def at_work(scene: Resolving) -> int:
    """Press, and look until the resolving Agent is at work: the Run's id."""
    answer = press(scene)
    assert answer.status_code == 201, answer.text
    scene.run = get_run(scene.client, answer.json()["run_id"])
    wait_until(lambda: (scene.look(), len(stand_in_claude.calls(scene.claude)) >= 2)[1])
    return scene.run["id"]


def second_conflict(scene: Resolving, rounds: int, *second: dict) -> tuple[str, int]:
    """Press, and land a second Conflict while the first round's Agent is at work. The Task's own
    commit and the Run's id.
    """
    held = scene.tmp_path / "held"
    block = VERIFIED.replace("resolve:\n", f"resolve:\n      rounds: {rounds}\n")
    ours = conflicting(scene, block, resolves(wait_for=str(held)), *second)
    run_id = at_work(scene)
    scene.land({"a.txt": "theirs again\n"})
    held.touch()
    return ours, run_id


def test_a_new_conflict_meanwhile_is_resolved_in_a_second_round(scene: Resolving) -> None:
    ours, run_id = second_conflict(scene, 2, resolves(text="both again\n"))

    done = ran_by(scene.client, run_id)

    assert done["state"] == "completed", done
    first, last = step(done)["output"]["resolved"]
    assert scene.parents(last["merge_commit"])[0] == first["merge_commit"]
    assert scene.parents(first["merge_commit"])[0] == ours
    assert last["merge_commit"] == scene.head
    assert assessment(scene)["resolution_tested"] is True


def test_rounds_spent_fail_the_run_and_put_the_branch_back(scene: Resolving) -> None:
    ours, run_id = second_conflict(scene, 1)

    done = ran_by(scene.client, run_id)

    assert (done["state"], step(done)["failure_reason"]) == ("failed", "merge_conflict")
    assert "1 round" in step(done)["failure_message"]
    assert scene.head == ours and scene.clean()


def test_a_failure_puts_the_branch_back_tells_the_agents_reason_and_is_retried_afresh(
    scene: Resolving, push_sender, claude: Path
) -> None:
    ours = conflicting(scene, VERIFIED, cannot("The two sides contradict."), resolves())
    register(scene.client)

    failed = resolved_run(scene)

    assert (failed["state"], step(failed)["failure_reason"]) == ("failed", "merge_conflict")
    assert "The two sides contradict." in step(failed)["failure_message"]
    assert "The two sides contradict." in str(sent(push_sender)[-1])
    assert scene.head == ours and scene.clean()
    assert assessment(scene)["resolution_tested"] is None

    retried = retry_run(scene.client, failed["id"])

    assert retried.status_code == 200, retried.text
    done = ran_by(scene.client, failed["id"])
    assert done["state"] == "completed", done
    assert [a["state"] for a in step(done)["attempts"]] == ["failed", "succeeded"]
    assert scene.parents(scene.head)[0] == ours


def test_cancel_during_a_round_puts_the_branch_back(scene: Resolving) -> None:
    release = scene.tmp_path / "release"
    ours = conflicting(scene, VERIFIED, resolves(wait_for=str(release)))
    run_id = at_work(scene)

    cancelled_and_stopped(scene.client, run_id)

    def is_back() -> bool:
        scene.look()
        return scene.head == ours and scene.clean()

    wait_until(is_back)
    assert get_run(scene.client, run_id)["state"] == "cancelled"
    assert assessment(scene)["resolve"]["offered"] is True


# --- tested, or not -------------------------------------------------------------------------------


def test_a_passed_github_check_on_the_head_makes_it_tested_until_you_commit_on_top(
    scene: Resolving,
) -> None:
    conflicting(scene, PLAIN, resolves())
    assert resolved_run(scene)["state"] == "completed"
    head = scene.head
    scene.github.open_pull_request_on(REPO, scene.branch, 7, head=head)

    scene.github.set_checks(REPO, head, Checks("none"))
    assert assessment(scene)["resolution_tested"] is False
    scene.github.set_checks(REPO, head, Checks("passed"))
    assert assessment(scene)["resolution_tested"] is True

    commit_files(scene.worktree, {"b.txt": "more\n"}, "mine")
    scene.github.open_pull_request_on(REPO, scene.branch, 7, head=scene.head)
    assert assessment(scene)["resolution_tested"] is False


def test_a_resolution_of_a_merge_step_skipped_as_untested_counts_too(scene: Resolving) -> None:
    scene.begin(PLAIN, resolves())
    scene.land({"a.txt": "theirs\n"})
    skipped = scene.go().checks()
    assert scene.merge(skipped)["state"] == "skipped", skipped

    found = assessment(scene)

    assert (found["resolution_tested"], found["resolve"], found["refusal"]) == (False, None, None)


def test_it_does_not_wait_for_the_tasks_blockers(scene: Resolving) -> None:
    conflicting(scene, VERIFIED, resolves())
    other = make_task(scene.client, scene.project["id"], "first")
    blocked = scene.client.post(
        f"/api/tasks/{scene.task['id']}/blockers", json={"blocker_id": other["id"]}
    )
    assert blocked.status_code in (200, 201), blocked.text

    assert resolved_run(scene)["state"] == "completed"


def test_accept_puts_the_resolution_back_and_verifies_it_again(scene: Resolving) -> None:
    held = scene.tmp_path / "held"
    ours = conflicting(scene, VERIFIED, resolves(wait_for=str(held)))
    run_id = at_work(scene)
    run_git(scene.repository, "tag", "--force", "moved", "main")
    held.touch()
    failed = ran_by(scene.client, run_id)
    assert step(failed)["failure_reason"] == "refs_changed", step(failed)
    assert "looks for a Conflict again" in step(failed)["accept_note"]
    assert scene.head == ours

    assert accept(scene.client, run_id).status_code == 200
    done = ran_by(scene.client, run_id)

    assert done["state"] == "completed", done
    [resolved] = step(done)["output"]["resolved"]
    assert (resolved["merge_commit"], resolved["tested"]) == (scene.head, "verify")


def test_the_agent_is_told_what_the_tasks_own_work_did_not_what_resolving_did(
    scene: Resolving, workflows: Path, claude: Path
) -> None:
    schema = "    output: {type: object, properties: {summary: {type: string}}}\n"
    write_workflow(workflows, "summed", flow(PLAIN).replace("Build it.\n", "Build it.\n" + schema))
    scene.begin(PLAIN)
    cancelled_and_stopped(scene.client, scene.run["id"])
    stand_in_claude.script(
        claude, **plays({"summary": "Wrote the opening."}, commit={"b.txt": "more\n"})
    )
    summed = dispatched(scene.client, scene.task["id"], "summed")
    settle(scene.client, summed["id"], "at_gate")
    cancelled_and_stopped(scene.client, summed["id"])
    scene.land({"a.txt": "theirs\n"})
    stand_in_claude.script(claude, **resolves())
    assert resolved_run(scene)["state"] == "completed"
    scene.land({"a.txt": "theirs once more\n"})
    stand_in_claude.script(claude, **resolves(text="both again\n"))

    assert resolved_run(scene)["state"] == "completed"

    assert "Wrote the opening." in str(stand_in_claude.calls(claude)[-1]["stdin"])


# --- a later Run's Merge step ----------------------------------------------------------------


def later_run(scene: Resolving, block: str, commit: dict[str, str] | None = None) -> dict:
    """A further Run of the Task, up to the end of its Merge step, with no check on GitHub."""
    write_workflow(scene.workflows, "later", flow(block))
    stand_in_claude.script(scene.claude, **plays(**({"commit": commit} if commit else {})))
    scene.run = dispatched(scene.client, scene.task["id"], "later")
    settle(scene.client, scene.run["id"], "at_gate")
    return scene.go().checks()


@pytest.mark.parametrize("block", ["", PLAIN])
def test_a_later_run_does_not_merge_a_resolution_nothing_tested(
    scene: Resolving, block: str
) -> None:
    conflicting(scene, "", resolves())
    assert resolved_run(scene)["state"] == "completed"
    resolution = scene.head

    done = later_run(scene, block, commit={"new.txt": "more\n"})

    step = scene.merge(done)
    assert step["state"] == "skipped", step
    assert "Nothing tested" in step["skip_reason"]
    assert step["output"]["resolved"] == []
    assert scene.head == scene.pushed != resolution
    assert "merge" not in kinds(scene.github)


def test_a_later_run_does_not_merge_what_a_skipped_step_left_untested(scene: Resolving) -> None:
    scene.begin(PLAIN, resolves())
    scene.land({"a.txt": "theirs\n"})
    skipped = scene.go().checks()
    assert scene.merge(skipped)["state"] == "skipped", skipped

    done = later_run(scene, PLAIN)

    assert scene.merge(done)["state"] == "skipped", scene.merge(done)
    assert "Nothing tested" in scene.merge(done)["skip_reason"]
    assert "merge" not in kinds(scene.github)


def test_a_later_run_merges_a_resolution_the_verify_commands_passed_on(scene: Resolving) -> None:
    conflicting(scene, VERIFIED, resolves())
    assert resolved_run(scene)["state"] == "completed"
    resolution = scene.head

    done = later_run(scene, "")

    assert scene.merge(done)["state"] == "succeeded", scene.merge(done)
    assert scene.merge(done)["output"]["head"] == resolution


def test_checks_that_were_all_skipped_leave_a_resolution_not_tested(scene: Resolving) -> None:
    conflicting(scene, PLAIN, resolves())
    assert resolved_run(scene)["state"] == "completed"
    scene.github.open_pull_request_on(REPO, scene.branch, 7, head=scene.head)

    scene.github.set_checks(REPO, scene.head, Checks("passed", none_succeeded=True))

    assert assessment(scene)["resolution_tested"] is False


def test_limits_raised_on_a_retry_reach_the_verify_round_and_the_next_round_of_a_press(
    scene: Resolving,
) -> None:
    held = scene.tmp_path / "held"
    fix = plays(
        {"outcome": "fixed", "summary": "Saw to it.", "questions": ""},
        commit={"a.txt": "both\n"},
        wait_for=str(held),
    )
    conflicting(
        scene, VERIFIED, cannot(), resolves(text="one\n"), fix, resolves(text="both again\n")
    )
    failed = resolved_run(scene)
    assert failed["state"] == "failed", failed
    again = retry_run(scene.client, failed["id"], {"limits": {"minutes": 77}})
    assert again.status_code == 200, again.text

    def attempts() -> list:
        scene.client.app.state.runs.look()
        return step(get_run(scene.client, failed["id"]))["attempts"]

    wait_until(lambda: len(attempts()) == 3)
    wait_until(lambda: len(stand_in_claude.calls(scene.claude)) == 4)
    scene.land({"a.txt": "theirs again\n"})
    held.touch()
    done = ran_by(scene.client, failed["id"])

    assert done["state"] == "completed", done
    with Session(scene.client.app.state.runs.engine) as db:
        query = select(Attempt).where(Attempt.step_id == step(done)["id"]).order_by(col(Attempt.id))
        assert [a.limits["minutes"] for a in db.exec(query)][-3:] == [77, 77, 77]
