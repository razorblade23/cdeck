"""The branch check after a step that changes files, where others work in the repository meanwhile:
what passes and fails as a Run meets it (ADR-0035). The rule itself is in `test_branch_check.py`.
"""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished, retry_run
from sqlmodel import Session, col, select
from test_file_changing_steps import BUILD, script, wait_until_called
from test_post_step_checks import failed_step, run_with_change
from test_start import started
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import switched_on

from cdeck.board.models import utcnow
from cdeck.git import GitError
from cdeck.workflows.models import Attempt, Run, Step


@pytest.fixture
def parallel(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    project = switched_on(client, git, tmp_path)
    return project


@pytest.fixture(autouse=True)
def build(parallel: dict, workflows: Path) -> None:
    write_workflow(workflows, "build", BUILD, projects=parallel["name"])


def task_of(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


def idle_with_branch(client: TestClient, host: FakeSessionHost, project: dict) -> dict:
    """A Task with a Worktree and its branch, and no Session."""
    task = make_task(client, project["id"], "other")
    started(client, task["id"])
    host.end(task["id"])
    return task_of(client, task["id"])


def commit_on(git: FakeGit, other: dict) -> None:
    git.commit(Path(other["worktree_path"]))


def rewrite(git: FakeGit, other: dict) -> None:
    git.rewrite_branch(*git.worktrees[Path(other["worktree_path"]).resolve()])


def build_while(
    client: TestClient,
    project: dict,
    claude: Path,
    tmp_path: Path,
    change: Callable[[], object],
) -> dict:
    task = make_task(client, project["id"], "mine")
    return run_with_change(client, "build", task, claude, tmp_path, change)


def test_two_parallel_steps_that_both_commit_both_complete_though_the_default_branch_moves(
    client: TestClient, git: FakeGit, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    first = make_task(client, parallel["id"], "first")
    second = make_task(client, parallel["id"], "second")
    gate = script(claude, tmp_path, held=True)
    client.app.state.runs._agent_step_limit = 2
    one = dispatched(client, first["id"], "build")
    two = dispatched(client, second["id"], "build")
    wait_until_called(claude, 2)

    commit_on(git, task_of(client, first["id"]))
    commit_on(git, task_of(client, second["id"]))
    git.commit(tmp_path / "repository")  # the default branch, as a pull moves it
    gate.touch()

    assert finished(client, one["id"])["state"] == "completed"
    assert finished(client, two["id"])["state"] == "completed"


def test_a_rewrite_of_the_branch_of_a_task_whose_session_was_live_at_the_start_passes(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = make_task(client, parallel["id"], "other")
    started(client, other["id"])  # live as the step begins
    other = task_of(client, other["id"])

    def rewrite_then_end() -> None:
        rewrite(git, other)
        session_host.end(other["id"])  # and gone as it ends

    run = build_while(client, parallel, claude, tmp_path, rewrite_then_end)

    assert run["state"] == "completed"


def test_a_rewrite_of_the_branch_of_a_task_whose_session_was_live_at_the_end_passes(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = idle_with_branch(client, session_host, parallel)

    def begin_and_rewrite() -> None:
        started(client, other["id"])  # not live as the step begins, live as it ends
        rewrite(git, other)

    run = build_while(client, parallel, claude, tmp_path, begin_and_rewrite)

    assert run["state"] == "completed"


def test_a_rewrite_of_a_task_whose_session_began_and_ended_in_the_step_fails_it(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = idle_with_branch(client, session_host, parallel)

    def come_and_go() -> None:
        started(client, other["id"])
        rewrite(git, other)
        session_host.end(other["id"])

    run = build_while(client, parallel, claude, tmp_path, come_and_go)

    assert failed_step(run)["failure_reason"] == "refs_changed"


def test_a_session_that_cannot_be_read_at_the_end_tells_of_none_and_never_fails_the_step_itself(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = idle_with_branch(client, session_host, parallel)

    def rewrite_then_lose_sight() -> None:
        rewrite(git, other)
        session_host.listing_failure = "tmux is gone"

    run = build_while(client, parallel, claude, tmp_path, rewrite_then_lose_sight)

    assert failed_step(run)["failure_reason"] == "refs_changed"  # not checks_unavailable


def test_a_session_seen_at_the_start_still_counts_when_none_can_be_read_at_the_end(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = make_task(client, parallel["id"], "other")
    started(client, other["id"])
    other = task_of(client, other["id"])

    def rewrite_then_lose_sight() -> None:
        rewrite(git, other)
        session_host.listing_failure = "tmux is gone"

    run = build_while(client, parallel, claude, tmp_path, rewrite_then_lose_sight)

    assert run["state"] == "completed"


def test_a_rewritten_branch_of_a_task_that_was_idle_the_whole_time_fails_the_step(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = idle_with_branch(client, session_host, parallel)

    run = build_while(client, parallel, claude, tmp_path, lambda: rewrite(git, other))

    step = failed_step(run)
    assert step["failure_reason"] == "refs_changed"
    assert other["worktree_branch"] in step["failure_message"]


def busy_other(client: TestClient, host: FakeSessionHost, project: dict) -> dict:
    """A Task whose Session is live, which makes it busy."""
    other = make_task(client, project["id"], "other")
    started(client, other["id"])
    return task_of(client, other["id"])


def test_a_busy_tasks_branch_that_was_deleted_with_its_work_fails_the_step(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = busy_other(client, session_host, parallel)
    commit_on(git, other)
    run = build_while(
        client,
        parallel,
        claude,
        tmp_path,
        lambda: git.delete_branch(tmp_path / "repository", other["worktree_branch"]),
    )

    assert failed_step(run)["failure_reason"] == "refs_changed"


def test_only_the_changes_that_fail_the_step_are_listed(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = idle_with_branch(client, session_host, parallel)
    repository = tmp_path / "repository"
    git.make_branch(repository, "merged")

    def change_them() -> None:
        git.commit(repository)  # the default branch
        commit_on(git, other)
        git.make_branch(repository, "worktree-agent-1")
        git.delete_branch(repository, "merged")
        git.make_tag(repository, "v2")
        git.move_tag(repository, "v1")

    run = build_while(client, parallel, claude, tmp_path, change_them)

    step = failed_step(run)
    assert [c["ref"] for c in step["ref_changes"]] == ["refs/tags/v1"]
    assert "v1" in step["failure_message"] and "main" not in step["failure_message"]


def test_the_steps_own_commit_on_the_default_branch_fails_the_step(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    task = make_task(client, parallel["id"], "mine")
    repository = tmp_path / "repository"

    def commit_and_merge() -> None:
        worktree = Path(task_of(client, task["id"])["worktree_path"])
        git.commit(worktree)
        git.merge_into_default(repository, git.head_of(worktree))

    run = run_with_change(client, "build", task, claude, tmp_path, commit_and_merge)

    assert [c["ref"] for c in failed_step(run)["ref_changes"]] == ["refs/heads/main"]


def test_a_move_git_cannot_look_into_counts_as_a_change_though_the_task_was_busy(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = busy_other(client, session_host, parallel)

    def unreadable(*args: Any) -> set[str]:
        raise GitError("cannot read")

    def commit_unreadably() -> None:
        rewrite(git, other)
        monkeypatch.setattr(git, "commits_between", unreadable)

    run = build_while(client, parallel, claude, tmp_path, commit_unreadably)

    assert failed_step(run)["failure_reason"] == "refs_changed"


def test_a_combine_step_of_the_task_during_the_step_makes_it_busy(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = idle_with_branch(client, session_host, parallel)

    def combine_and_rewrite() -> None:
        rewrite(git, other)
        with Session(client.app.state.engine) as db:
            run = Run(
                task_id=other["id"],
                workflow_id="join",
                workflow_name="join",
                workflow={},
                state="completed",
                task_title="other",
            )
            db.add(run)
            db.flush()
            db.add(
                Step(
                    run_id=run.id,
                    key="join",
                    position=0,
                    type="combine",
                    state="succeeded",
                    finished_at=utcnow(),
                )
            )
            db.commit()

    run = build_while(client, parallel, claude, tmp_path, combine_and_rewrite)

    assert run["state"] == "completed"


def test_a_combine_step_of_the_task_before_the_step_does_not(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = idle_with_branch(client, session_host, parallel)

    def old_combine_and_rewrite() -> None:
        rewrite(git, other)
        with Session(client.app.state.engine) as db:
            run = Run(
                task_id=other["id"],
                workflow_id="join",
                workflow_name="join",
                workflow={},
                state="completed",
                task_title="other",
            )
            db.add(run)
            db.flush()
            db.add(
                Step(
                    run_id=run.id,
                    key="join",
                    position=0,
                    type="combine",
                    state="succeeded",
                    finished_at=utcnow() - timedelta(hours=1),
                )
            )
            db.commit()

    run = build_while(client, parallel, claude, tmp_path, old_combine_and_rewrite)

    assert failed_step(run)["failure_reason"] == "refs_changed"


def test_an_attempt_made_before_the_busy_tasks_were_kept_knows_none(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
) -> None:
    other = busy_other(client, session_host, parallel)

    def forget_then_end() -> None:
        rewrite(git, other)
        with Session(client.app.state.engine) as db:
            for attempt in db.exec(select(Attempt).where(col(Attempt.state) == "running")):
                assert attempt.busy_tasks_before == [other["id"]]
                attempt.busy_tasks_before = None
                db.add(attempt)
            db.commit()
        session_host.end(other["id"])

    run = build_while(client, parallel, claude, tmp_path, forget_then_end)

    assert failed_step(run)["failure_reason"] == "refs_changed"


def test_a_stopping_step_of_the_task_at_the_start_makes_it_busy(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cdeck.workflows import occupancy
    from cdeck.workflows.models import StoppingAgent

    other = idle_with_branch(client, session_host, parallel)
    with Session(client.app.state.engine) as db:
        db.add(
            StoppingAgent(
                project_id=parallel["id"],
                task_id=other["id"],
                supervisor_pid=1,
                directory=str(tmp_path / "gone"),
            )
        )
        db.commit()
    monkeypatch.setattr(occupancy, "is_stopping", lambda agent: True)
    client.app.state.runs._agent_step_limit = 2  # the stopping step takes a place

    run = build_while(client, parallel, claude, tmp_path, lambda: rewrite(git, other))

    assert run["state"] == "completed"


def record_move(client: TestClient, other: dict, old: str, new: str) -> None:
    """What a Combine step of the other Task notes of a move of its branch that cdeck made."""
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=other["id"],
            workflow_id="join",
            workflow_name="join",
            workflow={},
            state="running",
            task_title="other",
        )
        db.add(run)
        db.flush()
        db.add(
            Step(
                run_id=run.id,
                key="combine",
                position=0,
                type="combine",
                state="running",
                branch_moves=[
                    {
                        "branch": other["worktree_branch"],
                        "old": old,
                        "new": new,
                        "at": utcnow().isoformat(),
                    }
                ],
            )
        )
        db.commit()


def test_a_commit_of_the_steps_first_attempt_on_the_default_branch_fails_its_retry(
    client: TestClient, git: FakeGit, parallel: dict, claude: Path, tmp_path: Path
) -> None:
    task = make_task(client, parallel["id"], "mine")
    repository = tmp_path / "repository"

    def commit_and_move_a_tag() -> None:
        git.commit(Path(task_of(client, task["id"])["worktree_path"]))
        git.move_tag(repository)

    run = run_with_change(client, "build", task, claude, tmp_path, commit_and_move_a_tag)
    assert failed_step(run)["failure_reason"] == "refs_changed"
    (tmp_path / "gate").unlink()
    gate = script(claude, tmp_path, held=True)
    calls = len(stand_in_claude.calls(claude))
    assert retry_run(client, run["id"]).status_code == 200
    wait_until_called(claude, calls + 1)

    worktree = Path(task_of(client, task["id"])["worktree_path"])
    git.merge_into_default(repository, git.head_of(worktree))
    gate.touch()

    again = finished(client, run["id"])
    assert [c["ref"] for c in failed_step(again)["ref_changes"]] == ["refs/heads/main"]


@pytest.mark.parametrize("moved_by", ["cdeck", "someone"])
def test_a_branch_that_cdeck_put_back_meanwhile_is_no_change_and_a_rewrite_still_is(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    parallel: dict,
    claude: Path,
    tmp_path: Path,
    moved_by: str,
) -> None:
    other = idle_with_branch(client, session_host, parallel)
    root = (tmp_path / "repository").resolve()
    branch = other["worktree_branch"]
    commit_on(git, other)
    old = git.branches[root, branch]

    def put_back() -> None:
        earlier = git._parents[old]
        git.branches[root, branch] = earlier
        if moved_by == "cdeck":
            record_move(client, other, old, earlier)

    run = build_while(client, parallel, claude, tmp_path, put_back)

    if moved_by == "cdeck":
        assert run["state"] == "completed"
    else:
        assert failed_step(run)["failure_reason"] == "refs_changed"
