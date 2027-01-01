"""After a step that changes files, cdeck compares branches, tags and nested Agent configuration
with what they were as it began; a change that was not expected fails the Step, and Accept carries
a Run on past one that failed only for branches or tags (ADR-0013).
"""

from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved
from httpx2 import Response
from run_helpers import GOOD_OUTPUT, approved_text, dispatched, finished, get_run, run_approval
from sqlmodel import Session, col, select
from test_agent_step_runs import linked_task
from test_file_changing_steps import BUILD, BUILD_THEN_BUILD, LOOK, wait_until_called
from test_projects import make_project
from test_sync import REPO
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import switched_on, updated

from cdeck.workflows import approval
from cdeck.workflows.models import Attempt


@pytest.fixture
def parallel(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    return switched_on(client, git, tmp_path)


def accept(client: TestClient, run_id: int, **body) -> Response:
    if "approved" not in body and (approved := run_approval(client, run_id)) is not None:
        body["approved"] = approved
    return client.post(f"/api/runs/{run_id}/accept", json=body)


def held_step(claude: Path, tmp_path: Path, **scenario) -> Path:
    """A step that waits for the returned file, then writes the files and succeeds."""
    gate = tmp_path / "gate"
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)],
        wait_for=str(gate),
        **scenario,
    )
    return gate


def run_with_change(
    client: TestClient,
    workflow: str,
    task: dict,
    claude: Path,
    tmp_path: Path,
    change: Callable[[], object] = lambda: None,
    **scenario,
) -> dict:
    """Dispatch, let `change` happen while the step runs, and give the Run once it has ended."""
    gate = held_step(claude, tmp_path, **scenario)
    run = dispatched(client, task["id"], workflow)
    wait_until_called(claude)
    change()
    gate.touch()
    return finished(client, run["id"])


def failed_step(run: dict) -> dict:
    return next(s for s in run["steps"] if s["state"] == "failed")


def test_a_rewritten_branch_fails_the_step_and_lists_old_and_new(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    repository = tmp_path / "repository"
    git.make_branch(repository, "release")
    old = git.branches_of(repository)["release"]

    def move() -> None:
        git.branches[repository.resolve(), "release"] = git._new_commit()

    run = run_with_change(client, "build", task, claude, tmp_path, move)

    assert run["state"] == "failed"
    step = failed_step(run)
    assert step["failure_reason"] == "refs_changed"
    assert "refs/heads/release" in step["failure_message"]
    change = next(c for c in step["ref_changes"] if c["ref"] == "refs/heads/release")
    assert change["old"] == old
    assert change["new"] == git.branches_of(repository)["release"] != old


def test_a_moved_tag_and_a_deleted_branch_fail_the_step(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    repository = tmp_path / "repository"
    git.make_branch(repository, "doomed")
    git.commit_on_branch(repository, "doomed")

    def damage() -> None:
        git.move_tag(repository)
        git.delete_branch(repository, "doomed")

    run = run_with_change(client, "build", task, claude, tmp_path, damage)

    step = failed_step(run)
    assert step["failure_reason"] == "refs_changed"
    changes = {c["ref"]: c for c in step["ref_changes"]}
    assert changes["refs/tags/v1"]["old"] and changes["refs/tags/v1"]["new"]
    assert changes["refs/heads/doomed"]["old"] and changes["refs/heads/doomed"]["new"] is None


def test_commits_on_the_tasks_own_branch_are_expected(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])

    def commit() -> None:
        stored = client.get(f"/api/tasks/{task['id']}").json()
        git.commit(Path(stored["worktree_path"]))

    run = run_with_change(client, "build", task, claude, tmp_path, commit)

    assert run["state"] == "completed"


def test_a_step_that_changed_nothing_passes(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])

    run = run_with_change(client, "build", task, claude, tmp_path)

    assert run["state"] == "completed"
    assert run["steps"][0]["ref_changes"] is None


def test_nested_agent_configuration_fails_the_step_naming_the_files(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])

    run = run_with_change(
        client,
        "build",
        task,
        claude,
        tmp_path,
        write_files={"pkg/.mcp.json": "{}", "pkg/sub/.claude/settings.json": "{}"},
    )

    step = failed_step(run)
    assert run["state"] == "failed"
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "pkg/.mcp.json" in step["failure_message"]
    assert "pkg/sub/.claude/settings.json" in step["failure_message"]
    assert step["ref_changes"] is None


def test_nested_codex_and_agents_folders_fail_the_step_naming_the_files(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])

    run = run_with_change(
        client,
        "build",
        task,
        claude,
        tmp_path,
        write_files={"pkg/.codex/hooks.json": "{}", "pkg/.agents/skills/x/SKILL.md": "x"},
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "pkg/.codex/hooks.json" in step["failure_message"]
    assert "pkg/.agents/skills/x/SKILL.md" in step["failure_message"]


def test_a_configuration_file_that_was_there_as_the_step_began_and_is_left_alone_passes(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    first = run_with_change(client, "build", task, claude, tmp_path)
    assert first["state"] == "completed"
    top = Path(client.get(f"/api/tasks/{task['id']}").json()["worktree_path"])
    (top / "docs").mkdir()
    (top / "docs" / ".mcp.json").write_text("{}")

    second = finished(client, dispatched(client, task["id"], "build")["id"])

    assert second["state"] == "completed"


def test_refs_and_configuration_together_fail_for_the_configuration_and_offer_no_accept(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])

    run = run_with_change(
        client,
        "build",
        task,
        claude,
        tmp_path,
        lambda: git.move_tag(tmp_path / "repository"),
        write_files={"a/.mcp.json": "{}"},
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "refs/tags/v1" in step["failure_message"]
    response = accept(client, run["id"])
    assert (response.status_code, response.json()["reason"]) == (409, "accept_not_offered")


def test_a_step_that_failed_otherwise_keeps_its_reason_and_names_the_ref_change_too(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    gate = tmp_path / "gate"
    stand_in_claude.script(
        claude,
        lines=[stand_in_claude.init(), stand_in_claude.result(None, is_error=True)],
        wait_for=str(gate),
    )
    run = dispatched(client, task["id"], "build")
    wait_until_called(claude)
    git.move_tag(tmp_path / "repository")
    gate.touch()

    step = failed_step(finished(client, run["id"]))

    assert step["failure_reason"] != "refs_changed"
    assert "refs/tags/v1" in step["failure_message"]
    assert accept(client, run["id"]).json()["reason"] == "accept_not_offered"


def test_a_step_that_may_not_change_files_is_not_checked(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    task = make_task(client, project["id"])

    run = run_with_change(
        client, "look", task, claude, tmp_path, write_files={"pkg/.mcp.json": "{}"}
    )

    assert run["state"] == "completed"


# --- Accept ----------------------------------------------------------------------------------


def moved_run(
    client: TestClient,
    git: FakeGit,
    parallel: dict,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
    text: str = BUILD,
) -> dict:
    write_workflow(workflows, "build", text, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    run = run_with_change(
        client, "build", task, claude, tmp_path, lambda: git.move_tag(tmp_path / "repository")
    )
    assert failed_step(run)["failure_reason"] == "refs_changed"
    return run


def test_accept_counts_the_step_as_succeeded_and_the_run_carries_on(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    run = moved_run(client, git, parallel, workflows, claude, tmp_path, BUILD_THEN_BUILD)
    calls = len(stand_in_claude.calls(claude))
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )

    response = accept(client, run["id"])

    assert response.status_code == 200, response.text
    done = finished(client, run["id"])
    assert done["state"] == "completed"
    first, second = done["steps"]
    assert (first["state"], first["accepted"]) == ("succeeded", True)
    assert first["ref_changes"][0]["ref"] == "refs/tags/v1"  # still there to look at
    assert first["attempts"][0]["state"] == "succeeded"
    assert second["state"] == "succeeded"
    assert len(stand_in_claude.calls(claude)) == calls + 1


def test_accept_restores_nothing(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    run = moved_run(client, git, parallel, workflows, claude, tmp_path)

    accept(client, run["id"])

    moved_to = failed_step(run)["ref_changes"][0]["new"]
    assert git.tags[(tmp_path / "repository").resolve(), "v1"] == moved_to


def test_accept_is_refused_for_a_run_that_did_not_fail(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    done = run_with_change(client, "build", task, claude, tmp_path)
    assert done["state"] == "completed"

    refused = accept(client, done["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "accept_not_offered")
    assert accept(client, 999).status_code == 404


def test_accept_is_an_approval_that_checks_the_issue_as_retry_does(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
) -> None:
    task = linked_task(client, github, tmp_path)
    projects = client.get("/api/projects").json()
    project = next(p for p in projects if p["id"] == task["project_id"])
    working_dir = Path(project["working_dir"])
    git.make_repository(working_dir)
    updated(client, project["id"], parallel_sessions=True)
    write_workflow(workflows, "build", BUILD, projects=project["name"])
    gate = held_step(claude, tmp_path)
    run = dispatched(client, task["id"], "build", approved_text("issue 1", ""))
    wait_until_called(claude)
    git.move_tag(working_dir)
    gate.touch()
    assert finished(client, run["id"])["state"] == "failed"

    missing = accept(client, run["id"])
    assert (missing.status_code, missing.json()["reason"]) == (422, "approval_required")
    github.edit_issue(REPO, 1, body="Changed after the failure")
    stale = accept(client, run["id"], approved=approved_text("issue 1", ""))
    assert (stale.status_code, stale.json()["reason"]) == (409, "issue_changed")
    assert get_run(client, run["id"])["state"] == "failed"

    (workflows / "build.yaml").unlink()  # Accept carries on with the Run's own copy
    shown = client.get(f"/api/runs/{run['id']}/text").json()
    assert shown == approved_text("issue 1", "Changed after the failure")
    ok = accept(client, run["id"], approved=shown)
    assert ok.status_code == 200, ok.text
    assert finished(client, run["id"])["state"] == "completed"


def passing_agent(claude: Path) -> None:
    """The next steps succeed and change nothing."""
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )


def test_accept_is_refused_once_the_task_has_a_later_run(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    older = moved_run(client, git, parallel, workflows, claude, tmp_path, BUILD_THEN_BUILD)
    assert failed_step(get_run(client, older["id"]))["can_accept"] is True
    passing_agent(claude)
    newer = finished(client, dispatched(client, older["task_id"], "build")["id"])
    assert newer["state"] == "completed"
    before = get_run(client, older["id"])
    assert failed_step(before)["can_accept"] is False
    calls = len(stand_in_claude.calls(claude))

    refused = accept(client, older["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "accept_not_offered")
    assert "later Run" in refused.json()["message"]
    after = get_run(client, older["id"])
    assert after["state"] == "failed"
    assert after["steps"] == before["steps"]
    assert len(stand_in_claude.calls(claude)) == calls
    summaries = client.get(f"/api/projects/{parallel['id']}/run-summaries").json()
    assert [s["run_id"] for s in summaries if s["task_id"] == older["task_id"]] == [newer["id"]]


def test_accept_of_an_older_run_waits_for_the_later_one_first(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    older = moved_run(client, git, parallel, workflows, claude, tmp_path)
    (tmp_path / "gate").unlink()
    gate = held_step(claude, tmp_path)
    newer = dispatched(client, older["task_id"], "build")

    refused = accept(client, older["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "run_unfinished")
    gate.touch()
    finished(client, newer["id"])
    moved(client, older["task_id"], "done")
    assert accept(client, older["id"]).json()["reason"] == "task_done"


def test_the_latest_of_two_failed_runs_is_the_one_that_is_accepted(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    older = moved_run(client, git, parallel, workflows, claude, tmp_path)
    task = client.get(f"/api/tasks/{older['task_id']}").json()
    (tmp_path / "gate").unlink()
    repository = tmp_path / "repository"
    newer = run_with_change(
        client, "build", task, claude, tmp_path, lambda: git.move_tag(repository)
    )
    assert failed_step(newer)["failure_reason"] == "refs_changed"

    refused = accept(client, older["id"])

    assert (refused.status_code, refused.json()["reason"]) == (409, "accept_not_offered")
    assert failed_step(get_run(client, newer["id"]))["can_accept"] is True
    taken = accept(client, newer["id"])
    assert taken.status_code == 200, taken.text
    assert finished(client, newer["id"])["state"] == "completed"


def test_a_run_begun_while_the_issue_is_read_refuses_the_accept(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = linked_task(client, github, tmp_path)
    project = client.get("/api/projects").json()[0]
    working_dir = Path(project["working_dir"])
    git.make_repository(working_dir)
    updated(client, project["id"], parallel_sessions=True)
    write_workflow(workflows, "build", BUILD, projects=project["name"])
    text = approved_text("issue 1", "")
    gate = held_step(claude, tmp_path)
    older = dispatched(client, task["id"], "build", text)
    wait_until_called(claude)
    git.move_tag(working_dir)
    gate.touch()
    assert finished(client, older["id"])["state"] == "failed"
    read_issue = approval.read_issue

    def read_while_another_run_begins_and_ends(*args):
        monkeypatch.setattr(approval, "read_issue", read_issue)
        passing_agent(claude)
        finished(client, dispatched(client, task["id"], "build", text)["id"])
        return read_issue(*args)

    monkeypatch.setattr(approval, "read_issue", read_while_another_run_begins_and_ends)
    refused = accept(client, older["id"], approved=text)

    assert (refused.status_code, refused.json()["reason"]) == (409, "accept_not_offered")
    assert get_run(client, older["id"])["state"] == "failed"


# --- the notice ------------------------------------------------------------------------------


def test_a_run_that_reached_a_file_changing_step_says_so(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])

    run = run_with_change(client, "build", task, claude, tmp_path)

    assert run["reached_file_changing_step"] is True


def test_a_run_of_read_only_steps_does_not(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "look", LOOK, projects="mine")
    task = make_task(client, project["id"])
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )

    run = finished(client, dispatched(client, task["id"], "look")["id"])

    assert run["reached_file_changing_step"] is False


def test_a_file_changing_step_not_yet_reached_does_not_count(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    text = LOOK + "  - id: implement\n    type: agent\n    prompt: Build it.\n"
    write_workflow(workflows, "both", text, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    gate = held_step(claude, tmp_path)

    run = dispatched(client, task["id"], "both")

    assert [s["key"] for s in run["steps"]] == ["build"]
    assert run["reached_file_changing_step"] is False
    gate.touch()
    assert finished(client, run["id"])["reached_file_changing_step"] is True


# --- ignored paths are left out when no ignore rules changed (ADR-0013) ---------------------


def worktree_after_a_first_run(
    client: TestClient, workflows: Path, parallel: dict, claude: Path, tmp_path: Path
) -> tuple[dict, Path]:
    """A Task whose Worktree exists, its first step run, ready for a second."""
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    assert run_with_change(client, "build", task, claude, tmp_path)["state"] == "completed"
    return task, Path(client.get(f"/api/tasks/{task['id']}").json()["worktree_path"])


def second_run(
    client: TestClient,
    task: dict,
    claude: Path,
    tmp_path: Path,
    change: Callable[[], object] = lambda: None,
    **scenario,
) -> dict:
    (tmp_path / "gate").unlink(missing_ok=True)
    return run_with_change(client, "build", task, claude, tmp_path, change, **scenario)


def test_configuration_a_step_installs_into_an_ignored_folder_is_not_a_change(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text(".venv/\nnode_modules/\n")

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        write_files={
            "backend/.venv/.gitignore": "*\n",
            "backend/.venv/lib/python3.12/site-packages/fastapi/.agents/skills/x/SKILL.md": "x",
            "backend/.venv/lib/python3.12/site-packages/sqlmodel/.claude/y.md": "y",
            "node_modules/pkg/.mcp.json": "{}",
        },
    )

    assert run["state"] == "completed"


def test_a_step_that_ignores_a_folder_and_plants_configuration_in_it_still_fails(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, _ = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        write_files={".gitignore": "foo/\n", "foo/.claude/settings.json": "{}"},
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "foo/.claude/settings.json" in step["failure_message"]


def test_configuration_in_a_folder_that_is_not_ignored_still_fails_where_others_are(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text(".venv/\n")

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        write_files={".venv/lib/.claude/x": "x", "pkg/.claude/x": "x"},
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "pkg/.claude/x" in step["failure_message"]
    assert ".venv" not in step["failure_message"]


def test_a_tracked_configuration_file_is_checked_where_a_pattern_matches_it(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text("settings.json\n")
    (top / "pkg/.claude").mkdir(parents=True)
    (top / "pkg/.claude/settings.json").write_text("one")
    git.tracked = {"pkg/.claude/settings.json"}

    run = second_run(
        client, task, claude, tmp_path, write_files={"pkg/.claude/settings.json": "two"}
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "pkg/.claude/settings.json" in step["failure_message"]


def test_an_attempt_that_kept_no_ignore_rules_is_checked_as_it_was(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text(".venv/\n")

    def forget_the_rules() -> None:
        with Session(client.app.state.engine) as db:
            for attempt in db.exec(select(Attempt).where(col(Attempt.state) == "running")):
                attempt.ignore_rules_before = None
                db.add(attempt)
            db.commit()

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        forget_the_rules,
        write_files={".venv/lib/.agents/x": "x"},
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert ".venv/lib/.agents/x" in step["failure_message"]


def test_ignore_rules_that_cannot_be_read_after_the_step_fail_it_as_unchecked(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text(".venv/\n")

    def break_git() -> None:
        git.ignore_failure = "fatal: no rules for you"

    run = second_run(
        client, task, claude, tmp_path, break_git, write_files={".venv/.mcp.json": "{}"}
    )

    step = failed_step(run)
    assert step["failure_reason"] == "checks_unavailable"
    assert "no rules for you" in step["failure_message"]


def test_ignore_rules_that_cannot_be_read_as_the_step_begins_fail_it_before_it_runs(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])
    task = make_task(client, parallel["id"])
    git.ignore_failure = "fatal: no rules for you"
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)]
    )

    run = finished(client, dispatched(client, task["id"], "build")["id"])

    assert failed_step(run)["failure_reason"] == "checks_unavailable"


def test_a_step_that_untracks_configuration_in_an_ignored_folder_and_rewrites_it_still_fails(
    client: TestClient, git: FakeGit, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text("vendor/\n")
    (top / "vendor/sub/.claude").mkdir(parents=True)
    (top / "vendor/sub/.claude/settings.json").write_text("one")
    git.tracked = {"vendor/sub/.claude/settings.json"}

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        git.tracked.clear,  # as `git rm --cached` does
        write_files={"vendor/sub/.claude/settings.json": "two"},
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "vendor/sub/.claude/settings.json" in step["failure_message"]


def test_a_step_that_adds_a_gitignore_that_ignores_itself_and_plants_configuration_fails(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, _ = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        write_files={"d/.gitignore": ".claude\n", "d/.claude/settings.json": "{}"},
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "d/.claude/settings.json" in step["failure_message"]


def test_configuration_in_a_folder_the_repository_ignores_by_name_is_still_checked(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text(".claude/\n.venv/\n")

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        write_files={
            "packages/app/.claude/settings.json": "{}",
            ".venv/lib/.agents/x": "x",
        },
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "packages/app/.claude/settings.json" in step["failure_message"]
    assert ".venv" not in step["failure_message"]


# --- ignore rules that were only added (ADR-0013) -------------------------------------------


@pytest.mark.parametrize(
    "installed",
    [
        ".venv/lib/python3.13/site-packages/fastapi/.agents/skills/fastapi/SKILL.md",
        "node_modules/pkg/.claude/settings.json",
        ".ruff_cache/0.1/.mcp.json",
    ],
)
def test_a_new_gitignore_does_not_stop_older_rules_leaving_folders_out(
    client: TestClient,
    parallel: dict,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
    installed: str,
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text(".venv/\nnode_modules/\n.ruff_cache/\n")

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        write_files={installed: "x", "apps/x/.pytest_cache/.gitignore": "*\n"},
    )

    assert run["state"] == "completed"


def test_configuration_outside_the_older_rules_still_fails_where_a_gitignore_is_new(
    client: TestClient, parallel: dict, workflows: Path, claude: Path, tmp_path: Path
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text(".venv/\n")

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        write_files={
            ".venv/lib/.agents/x": "x",
            "apps/x/.pytest_cache/.gitignore": "*\n",
            "pkg/.claude/settings.json": "{}",
        },
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert "pkg/.claude/settings.json" in step["failure_message"]
    assert ".venv" not in step["failure_message"]


@pytest.mark.parametrize("planted", ["d/.claude/settings.json", "d/sub/.claude/settings.json"])
def test_a_new_gitignore_cannot_hide_what_is_planted_beside_it(
    client: TestClient,
    parallel: dict,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
    planted: str,
) -> None:
    task, _ = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)

    run = second_run(
        client, task, claude, tmp_path, write_files={"d/.gitignore": "*\n", planted: "{}"}
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert planted in step["failure_message"]


@pytest.mark.parametrize("edit", ["changed", "removed"])
def test_a_rules_file_that_was_changed_or_removed_has_everything_checked(
    client: TestClient,
    parallel: dict,
    workflows: Path,
    claude: Path,
    tmp_path: Path,
    edit: str,
) -> None:
    task, top = worktree_after_a_first_run(client, workflows, parallel, claude, tmp_path)
    (top / ".gitignore").write_text(".venv/\n")
    (top / "pkg").mkdir()
    (top / "pkg/.gitignore").write_text("one\n")

    def touch_the_rules() -> None:
        if edit == "removed":
            (top / "pkg/.gitignore").unlink()
        else:
            (top / "pkg/.gitignore").write_text("two\n")

    run = second_run(
        client,
        task,
        claude,
        tmp_path,
        touch_the_rules,
        write_files={".venv/lib/.agents/x": "x"},
    )

    step = failed_step(run)
    assert step["failure_reason"] == "nested_configuration_changed"
    assert ".venv/lib/.agents/x" in step["failure_message"]
