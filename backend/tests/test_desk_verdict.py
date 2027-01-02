"""What the Desk says of a Run's verdict (ADR-0073): ready under To review, not ready under
Needs you with its reason, and anything else under To review as neither. The Project has a layout
of its own (see `test_merge_verdict`).
"""

from pathlib import Path

import pytest
import test_merge_verdict
from fake_git import FakeGit
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import retry_run
from sqlmodel import Session, select
from test_combine_steps import ended
from test_desk import add_run, section
from test_merge_verdict import (
    BUILT,
    CLEAN,
    KEYS,
    PASSED,
    Ran,
    build,
    merge,
    standard,
    verdict,
)
from test_projects import make_project
from test_tasks import make_task

from cdeck.board.models import Task
from cdeck.workflows.models import Step

start = test_merge_verdict.start

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]

GUARDED = {"when": {"result": ["passed"]}, "otherwise": "The suite is {{ prove.result }}."}


def stopped_by_the_suite(start, **settings) -> Ran:
    """A Run whose Guard stops it before the Merge step, as its tests failed."""
    steps = standard(**KEYS)
    steps[2]["guard"] = GUARDED
    ran = start(steps, BUILT, CLEAN, {"result": "failed"}, **settings)
    ended(ran.client, ran.run["id"])
    return ran


def listed(client: TestClient) -> tuple[list[dict], list[dict]]:
    """The Run items of Needs you, and To review."""
    needs = [i for i in section(client, "needs_you") if i["kind"] == "run"]
    return needs, section(client, "to_review")


@pytest.mark.parametrize("repo", [True, False])
def test_a_ready_run_is_under_to_review_as_ready(start, repo: bool) -> None:
    ran = start(standard(**KEYS), BUILT, CLEAN, PASSED, repo=repo, merge_without_you=False)
    assert verdict(ended(ran.client, ran.run["id"]))["ready"] is True

    needs, [item] = listed(ran.client)

    assert needs == []
    assert (item["run_id"], item["ready"]) == (ran.run["id"], True)


def test_a_run_that_is_not_ready_needs_you_with_its_reason(start) -> None:
    ran = stopped_by_the_suite(start, repo=False)

    [item], review = listed(ran.client)

    assert review == []
    assert (item["run_id"], item["state"]) == (ran.run["id"], "completed")
    assert item["merge_reason"] == "The suite is failed."
    assert item["needs_you_since"] is not None


def test_it_needs_you_until_the_task_has_a_newer_run(start) -> None:
    ran = stopped_by_the_suite(start)
    newer = add_run(ran.client, ran.task, "running", ("craft", "agent"))

    assert listed(ran.client) == ([], [])
    assert [i["run_id"] for i in section(ran.client, "in_progress")] == [newer]


def test_it_needs_you_until_the_task_is_done(start) -> None:
    ran = stopped_by_the_suite(start)

    moved(ran.client, ran.task["id"], "done")

    assert listed(ran.client) == ([], [])


@pytest.mark.parametrize("stopped", [True, False])
def test_a_commit_since_the_verdict_ends_it(start, stopped: bool) -> None:
    if stopped:
        ran = stopped_by_the_suite(start)
    else:
        ran = start(standard(**KEYS), BUILT, CLEAN, PASSED, merge_without_you=False)
        ended(ran.client, ran.run["id"])

    ran.git.commit(ran.worktree)

    needs, [item] = listed(ran.client)
    assert needs == []
    assert item["ready"] is False


def test_a_branch_that_cannot_be_read_counts_as_commits_since(start, git: FakeGit) -> None:
    ran = stopped_by_the_suite(start)
    with Session(ran.client.app.state.engine) as db:
        db.get(Task, ran.task["id"]).worktree_branch = "gone"
        db.commit()

    needs, [item] = listed(ran.client)

    assert needs == []
    assert item["ready"] is False


def test_a_run_your_answer_at_a_gate_ended_stays_under_to_review(start) -> None:
    gate = {
        "id": "overrule",
        "type": "gate",
        "message": "Go on?",
        "answers": ["go", "stop"],
        "guard": {"when": {"answer": ["go"]}, "otherwise": "You stopped it."},
    }
    ran = start([build(), gate, merge()], BUILT)
    ran.go("stop")

    needs, [item] = listed(ran.client)

    assert needs == []
    assert item["ready"] is False


def test_a_run_that_is_not_ready_and_changed_no_file_stays_under_to_review(start) -> None:
    think = {"id": "think", "type": "agent", "changes_files": False, "prompt": "Think."}
    word = {"type": "string", "enum": ["yes", "no"]}
    think["output"] = {"type": "object", "properties": {"go": word}}
    think["guard"] = {"when": {"go": ["yes"]}, "otherwise": "Nothing to do."}
    ran = start([think, build(), merge()], {"go": "no"})
    assert verdict(ended(ran.client, ran.run["id"]))["ready"] is False

    needs, [item] = listed(ran.client)

    assert needs == []
    assert item["ready"] is False


def test_a_run_of_a_workflow_with_no_merge_step_is_under_to_review(start) -> None:
    ran = start([build()], BUILT)
    ended(ran.client, ran.run["id"])

    needs, [item] = listed(ran.client)

    assert needs == []
    assert item["ready"] is False


def test_a_run_that_failed_at_its_merge_step_is_listed_once_with_the_verdicts_reason(
    start,
) -> None:
    ran = start([build(), merge()], BUILT)
    ran.git.default_conflict_failure = "no merge-tree"
    found = verdict(ended(ran.client, ran.run["id"]))

    [item], review = listed(ran.client)

    assert review == []
    assert (item["state"], item["merge_reason"]) == ("failed", found["reason"])
    assert found["reason"]

    ran.git.default_conflict_failure = None
    assert retry_run(ran.client, ran.run["id"]).status_code == 200
    ended(ran.client, ran.run["id"])
    assert listed(ran.client)[0] == []


def test_a_failed_merge_step_with_no_reason_gets_the_words_of_its_code(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    run = add_run(
        client,
        task,
        "failed",
        ("ship", "agent"),
        merge_verdict={"ready": False, "code": "time_limit", "changed_files": True},
    )
    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == run)).one()
        step.type, step.state = "merge", "failed"
        db.commit()

    [item], _ = listed(client)

    assert item["merge_reason"] == "The step ran out of time."


def test_a_run_that_failed_before_its_merge_step_has_no_reason(start) -> None:
    ran = start(
        [build(), {"id": "hold", "type": "gate", "message": "Go on?", "answers": ["go"]}, merge()],
        BUILT,
    )
    add_run(ran.client, ran.task, "failed", ("craft", "agent"))

    [item], _ = listed(ran.client)

    assert item["merge_reason"] is None


class Counted:
    """The git adapter, noting each method the Desk calls on it."""

    def __init__(self, git) -> None:
        self.git, self.calls = git, []

    def __getattr__(self, name: str):
        self.calls.append(name)
        return getattr(self.git, name)


def git_calls(client: TestClient, git: FakeGit) -> list[str]:
    counted = Counted(git)
    client.app.state.git = counted
    try:
        section(client, "to_review")
    finally:
        client.app.state.git = git
    return counted.calls


def judged(client: TestClient, project: dict, ready: bool) -> None:
    task = make_task(client, project["id"])
    with Session(client.app.state.engine) as db:
        db.get(Task, task["id"]).worktree_branch = f"work-{task['id']}"
        db.commit()
    add_run(
        client,
        task,
        "completed",
        ("craft", "agent"),
        merge_verdict={"ready": ready, "commit": "a" * 40, "changed_files": True},
    )


def test_the_git_calls_grow_with_the_projects_not_with_the_runs(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = make_project(client, tmp_path / "a", "first")
    judged(client, first, ready=True)

    assert git_calls(client, git) == ["refs"]

    judged(client, first, ready=False)
    judged(client, first, ready=True)
    assert git_calls(client, git) == ["refs"]

    judged(client, make_project(client, tmp_path / "b", "second"), ready=False)
    assert git_calls(client, git) == ["refs", "refs"]
