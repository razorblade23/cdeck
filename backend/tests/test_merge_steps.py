"""A Merge step: a Run merges its Task's branch through the Pull request, if the Project lets Runs
merge without you, and holds back rather than guesses (ADR-0042). Through the HTTP API with the
fake GitHub and the fake git.
"""

from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit, FileDiff
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from intake_helpers import sync_and_take_on
from run_helpers import dispatched, get_run, retry_run
from sqlmodel import Session, select
from step_context import StepContext
from test_blockers import block
from test_combine_steps import ended, step_of
from test_gate_steps import answer
from test_join_steps import settle
from test_run_notifications import sent
from test_sync import REPO
from test_tasks import make_task
from test_web_push import register
from track_helpers import NO_LONGER, assess, lanes, no_longer, project_of
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.github import Checks, FailedCheck
from cdeck.workflows.merge_step import failed_checks_message, finish_owed
from cdeck.workflows.models import Step

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]

BUILD_THEN_MERGE = """\
version: 1
projects: [alpha]
steps:
  - id: build
    type: agent
    prompt: Build it.
  - id: merge
    type: merge
  - id: say
    type: notify
    message: "Done with {{ task.title }}."
"""
# A Gate before the Merge step, where a test sets the scene.
BUILD_GATE_MERGE = """\
version: 1
projects: [alpha]
steps:
  - id: build
    type: agent
    prompt: Build it.
  - id: ask
    type: gate
    message: Merge it?
    answers: [go]
  - id: merge
    type: merge
"""
BUILT = {"lines": [stand_in_claude.init(), stand_in_claude.result()]}


def task_of(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def kinds(github: FakeGitHub) -> list[str]:
    return [write[0] for write in github.writes]


@pytest.fixture
def allowed(client: TestClient, project: dict) -> dict:
    """The Project, which lets Runs merge without you."""
    return updated(client, project["id"], merge_without_you=True)


def run_of(
    client: TestClient, project: dict, workflows: Path, claude: Path, text: str = BUILD_THEN_MERGE
) -> tuple[dict, dict]:
    write_workflow(workflows, "flow", text)
    stand_in_claude.script(claude, **BUILT)
    task = make_task(client, project["id"], "the work")
    return task, dispatched(client, task["id"], "flow")


class Scene:
    """A Run held At a Gate just before its Merge step, with the branch as the Agent left it."""

    def __init__(self, client, git, github, project, task, run) -> None:
        self.client, self.git, self.github = client, git, github
        self.project, self.task, self.run = project, task, run

    @property
    def branch(self) -> str:
        return task_of(self.client, self.task)["worktree_branch"]

    @property
    def worktree(self) -> str:
        return task_of(self.client, self.task)["worktree_path"]

    @property
    def repository(self) -> Path:
        return Path(self.project["working_dir"])

    @property
    def head(self) -> str:
        return self.git.branches_of(self.repository)[self.branch]

    def go(self) -> dict:
        assert answer(self.client, self.run["id"], "go").status_code == 200
        return ended(self.client, self.run["id"])

    def stopped(self, code: str) -> dict:
        """Go on, and see the Merge step Fail with this code and merge nothing."""
        done = self.go()
        assert done["state"] == "failed", done
        step = step_of(done, "merge")
        assert (step["state"], step["failure_reason"]) == ("failed", code), step
        assert "merge" not in kinds(self.github)
        return step


@pytest.fixture
def scene(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
    allowed: dict,
) -> Scene:
    github.add_repo(REPO)
    task, run = run_of(client, project, workflows, claude, BUILD_GATE_MERGE)
    run = settle(client, run["id"], "at_gate")
    return Scene(client, git, github, project, task, run)


# --- a Run that merges ------------------------------------------------------------------------


def test_a_run_merges_its_branch_and_the_task_is_in_done_once_the_run_ended(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
    allowed: dict,
) -> None:
    updated(client, project["id"], merge_method="squash")
    task, run = run_of(client, project, workflows, claude)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    step = step_of(done, "merge")
    [(_, branch)] = git.pushed
    head = git.branches_of(Path(project["working_dir"]))[branch]
    assert step["state"] == "succeeded"
    assert step["output"]["head"] == head
    assert step["output"]["method"] == "squash"
    assert step["output"]["pull_request"].startswith(f"https://github.com/{REPO}/pull/")
    assert step["output"]["merge_commit"]
    assert [(w[0], w[3]) for w in github.writes if w[0] == "merge"] == [("merge", "squash")]
    assert kinds(github) == ["create_ready_pull_request", "merge"]
    found = task_of(client, task)
    assert found["column"] == "done"
    assert found["merged_pull_request_url"] == step["output"]["pull_request"]


def test_the_pull_request_has_the_title_and_the_description_the_dialog_fills_in(
    client: TestClient,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
    allowed: dict,
) -> None:
    task, run = run_of(client, project, workflows, claude)
    shown = client.get(f"/api/tasks/{task['id']}/merge").json()

    ended(client, run["id"])

    [(_, _, _, title, body)] = [w for w in github.writes if w[0] == "create_ready_pull_request"]
    assert (title, body) == (shown["title"], shown["body"]) == ("the work", "")


def test_a_draft_pull_request_is_marked_ready_and_then_merged(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    github.open_pull_request_on(REPO, scene.branch, draft=True, head=scene.head)

    done = scene.go()

    assert done["state"] == "completed", done
    assert kinds(github) == ["mark_ready", "merge"]


def test_the_merge_is_for_exactly_the_head_it_looked_at(scene: Scene, github: FakeGitHub) -> None:
    head = scene.head

    scene.go()

    assert [w[4] for w in github.writes if w[0] == "merge"] == [head]


def test_a_gate_before_the_merge_step_holds_the_run_until_the_user_answers(
    scene: Scene, github: FakeGitHub
) -> None:
    assert github.writes == []
    assert scene.run["state"] == "at_gate"

    scene.go()

    assert "merge" in kinds(github)


def test_the_run_goes_on_after_the_merge_with_the_steps_that_may_follow(
    client: TestClient, workflows: Path, claude: Path, project: dict, allowed: dict
) -> None:
    task, run = run_of(client, project, workflows, claude)

    done = ended(client, run["id"])

    assert [(s["key"], s["state"]) for s in done["steps"]] == [
        ("build", "succeeded"),
        ("merge", "succeeded"),
        ("say", "succeeded"),
    ]


# --- Skipped ----------------------------------------------------------------------------------


def test_the_step_is_skipped_with_its_reason_while_the_switch_is_off_and_the_run_carries_on(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
) -> None:
    task, run = run_of(client, project, workflows, claude)

    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    step = step_of(done, "merge")
    assert step["state"] == "skipped"
    assert "Let Runs merge without you" in step["skip_reason"]
    assert step_of(done, "say")["state"] == "succeeded"
    assert github.writes == [] and git.pushed == []
    assert task_of(client, task)["column"] != "done"


def test_turning_the_switch_off_between_dispatch_and_the_step_is_obeyed(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    updated(client, scene.project["id"], merge_without_you=False)

    done = scene.go()

    assert done["state"] == "completed", done
    assert step_of(done, "merge")["state"] == "skipped"
    assert github.writes == []


def test_turning_the_switch_off_while_the_step_is_under_way_stops_it_before_it_writes(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    # The last thing the step reads of git before it writes to GitHub.
    git.during_check = lambda: updated(client, scene.project["id"], merge_without_you=False)

    done = scene.go()

    assert done["state"] == "completed", done
    assert step_of(done, "merge")["state"] == "skipped"
    assert github.writes == [] and git.pushed == []


def test_the_step_is_skipped_for_a_project_with_no_github_repo(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    updated(client, scene.project["id"], github_repo=None)

    done = scene.go()

    assert step_of(done, "merge")["state"] == "skipped"
    assert "no GitHub repo" in step_of(done, "merge")["skip_reason"]
    assert github.writes == []


# --- what holds the step back -----------------------------------------------------------------


def test_a_conflict_with_the_default_branch_fails_the_step(scene: Scene, git: FakeGit) -> None:
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py", "b.py"]

    step = scene.stopped("merge_conflict")

    assert "a.py, b.py" in step["failure_message"]
    assert "Resolve" in step["failure_message"]
    assert "as it then stands" in step["failure_message"]


def test_a_conflict_that_could_not_be_checked_fails_the_step(scene: Scene, git: FakeGit) -> None:
    git.default_conflict_failure = "no merge-tree"

    scene.stopped("merge_unchecked")


def test_changes_under_the_github_folder_fail_the_step(scene: Scene, git: FakeGit) -> None:
    git.diffs[scene.repository.resolve(), scene.branch] = [
        FileDiff(".github/workflows/ci.yml", 1, 0),
        FileDiff("src/a.py", 1, 0),
    ]

    step = scene.stopped("merge_github_changes")

    assert ".github/workflows/ci.yml" in step["failure_message"]


def test_a_diff_that_could_not_be_read_fails_the_step_rather_than_guess(
    scene: Scene, git: FakeGit
) -> None:
    git.diff_failure = "bad object"

    scene.stopped("merge_unchecked")


def test_uncommitted_work_fails_the_step(scene: Scene) -> None:
    (Path(scene.worktree) / "notes.txt").write_text("not committed")

    scene.stopped("merge_worktree_dirty")


def test_work_that_could_not_be_checked_fails_the_step(scene: Scene, git: FakeGit) -> None:
    git.unchecked_failure = "disk on fire"

    scene.stopped("merge_worktree_dirty")


def test_a_branch_that_moved_after_the_runs_last_change_fails_the_step(
    scene: Scene, git: FakeGit
) -> None:
    git.commit(Path(scene.worktree))  # a Session on the Task committed meanwhile

    step = scene.stopped("merge_branch_moved")

    assert "as it then stands" in step["failure_message"] or "Retry" in step["failure_message"]


def test_a_failed_check_fails_the_step(scene: Scene, github: FakeGitHub) -> None:
    github.set_checks(REPO, scene.head, Checks("failed", (FailedCheck("ci / test"),)))

    step = scene.stopped("merge_check_failed")

    assert "ci / test" in step["failure_message"]


JOB = "https://github.com/o/r/actions/runs/1/job/2"
OTHER = "https://github.com/o/r/actions/runs/1/job/3"


def test_a_failed_check_with_a_step_and_a_page_says_both(scene: Scene, github: FakeGitHub) -> None:
    failed = FailedCheck("checks", JOB, "Backend lint and format")
    github.set_checks(REPO, scene.head, Checks("failed", (failed,)))

    message = scene.stopped("merge_check_failed")["failure_message"]

    assert f"checks (Backend lint and format): {JOB}" in message
    assert "Fix it in a Session, then Retry" in message
    assert not any(line.startswith(" ") for line in message.splitlines())


def test_each_failed_check_has_a_line(scene: Scene, github: FakeGitHub) -> None:
    failed = (FailedCheck("checks", JOB, "Lint"), FailedCheck("build", OTHER))
    github.set_checks(REPO, scene.head, Checks("failed", failed))

    lines = scene.stopped("merge_check_failed")["failure_message"].splitlines()

    assert f"checks (Lint): {JOB}" in lines
    assert f"build: {OTHER}" in lines


@pytest.mark.parametrize(
    ("failed", "expected"),
    [
        (FailedCheck("ci"), "Failed:\nci"),
        (FailedCheck("build", OTHER), f"Failed:\nbuild: {OTHER}"),
        (FailedCheck("checks", JOB, "Lint"), f"Failed:\nchecks (Lint): {JOB}"),
        (FailedCheck("checks", None, "Lint"), "Failed:\nchecks (Lint)"),
    ],
)
def test_the_failed_checks_message_names_step_and_page_where_known(
    failed: FailedCheck, expected: str
) -> None:
    assert failed_checks_message((failed,)) == expected


def test_the_checks_of_the_commit_that_was_pushed_are_what_counts(
    scene: Scene, github: FakeGitHub
) -> None:
    # The Pull request GitHub shows is at an older commit, whose checks passed.
    github.open_pull_request_on(REPO, scene.branch, head="1" * 40)
    github.set_checks(REPO, "1" * 40, Checks("passed"))
    github.set_checks(REPO, scene.head, Checks("failed", (FailedCheck("ci"),)))

    scene.stopped("merge_check_failed")


def test_a_pull_request_into_another_branch_fails_the_step(
    scene: Scene, github: FakeGitHub
) -> None:
    github.open_pull_request_on(REPO, scene.branch, base="release", head=scene.head)

    scene.stopped("merge_wrong_base")


def test_a_branch_that_could_not_be_pushed_fails_the_step(scene: Scene, git: FakeGit) -> None:
    git.push_failure = "rejected"

    step = scene.stopped("merge_push_failed")

    assert "rejected" in step["failure_message"]


def test_github_not_answering_fails_the_step(scene: Scene, github: FakeGitHub) -> None:
    github.failure = "down"

    scene.stopped("merge_github_unavailable")


def test_a_merge_github_refuses_fails_the_step_with_its_reason(
    scene: Scene, github: FakeGitHub
) -> None:
    github.merge_failure = "Required status check is expected"

    step = scene.stopped("merge_refused")

    assert "Required status check is expected" in step["failure_message"]


def test_a_head_that_changed_on_github_fails_the_step_and_merges_nothing(
    scene: Scene, github: FakeGitHub
) -> None:
    github.branch_tips[REPO, scene.branch] = "f" * 40

    scene.stopped("merge_refused")


def test_a_failed_step_lists_the_run_under_needs_you_and_notifies_and_leaves_the_branch(
    client: TestClient, scene: Scene, git: FakeGit, push_sender: FakePushSender
) -> None:
    register(client)
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    head = scene.head

    scene.stopped("merge_conflict")

    [item] = [i for i in client.get("/api/desk").json()["needs_you"] if i["kind"] == "run"]
    assert item["run_id"] == scene.run["id"]
    assert "conflicts" in sent(push_sender)[-1]["text"].lower()
    assert scene.head == head
    assert task_of(client, scene.task)["column"] != "done"


# --- Retry ------------------------------------------------------------------------------------


def test_retry_after_the_cause_is_dealt_with_merges(
    client: TestClient, scene: Scene, git: FakeGit, github: FakeGitHub
) -> None:
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    git.default_clashes.clear()  # resolved in a Session

    assert retry_run(client, scene.run["id"]).status_code == 200
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert step_of(done, "merge")["state"] == "succeeded"
    assert kinds(github).count("merge") == 1
    assert task_of(client, scene.task)["column"] == "done"


def test_retry_takes_the_branch_as_it_then_stands_as_the_one_accepted(
    client: TestClient, scene: Scene, git: FakeGit, github: FakeGitHub
) -> None:
    git.commit(Path(scene.worktree))
    scene.stopped("merge_branch_moved")
    moved_to = scene.head

    assert retry_run(client, scene.run["id"]).status_code == 200
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert step_of(done, "merge")["output"]["head"] == moved_to


def test_retry_looks_at_everything_else_afresh(
    client: TestClient, scene: Scene, git: FakeGit, github: FakeGitHub
) -> None:
    git.commit(Path(scene.worktree))
    scene.stopped("merge_branch_moved")
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]

    assert retry_run(client, scene.run["id"]).status_code == 200
    done = ended(client, scene.run["id"])

    assert step_of(done, "merge")["failure_reason"] == "merge_conflict"
    assert "merge" not in kinds(github)


def test_retry_after_a_failed_check_merges_once_the_checks_passed(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    github.set_checks(REPO, scene.head, Checks("failed", (FailedCheck("ci"),)))
    scene.stopped("merge_check_failed")
    github.set_checks(REPO, scene.head, Checks("passed"))

    assert retry_run(client, scene.run["id"]).status_code == 200
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1


def test_retry_after_the_user_merged_by_hand_on_github_succeeds_without_merging_again(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    github.merge_pull_request(REPO, scene.branch, 7, head_commit=scene.head, merge_commit="a" * 40)

    assert retry_run(client, scene.run["id"]).status_code == 200
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert step_of(done, "merge")["output"]["merge_commit"] == "a" * 40
    assert "merge" not in kinds(github)
    assert task_of(client, scene.task)["column"] == "done"


def test_the_already_merged_answer_comes_before_everything_found_of_the_branch(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    github.merge_pull_request(REPO, scene.branch, 7, head_commit=scene.head, merge_commit="b" * 40)
    git.diffs[scene.repository.resolve(), scene.branch] = [FileDiff(".github/x.yml", 1, 0)]

    done = scene.go()

    assert done["state"] == "completed", done
    assert github.writes == [] and git.pushed == []


def test_a_merge_whose_answer_was_lost_is_found_to_be_made_and_recorded_once(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    github.merge_answer_lost = True

    done = scene.go()

    assert done["state"] == "completed", done
    assert step_of(done, "merge")["state"] == "succeeded"
    assert kinds(github).count("merge") == 1
    assert task_of(client, scene.task)["column"] == "done"


def test_a_crash_between_githubs_merge_and_the_record_is_made_good_on_the_next_look(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    def crash() -> None:
        github.after_merge = None
        raise RuntimeError("cdeck went down")

    github.after_merge = crash
    assert answer(client, scene.run["id"], "go").status_code == 200
    client.app.state.runs.look()  # the look that crashed: nothing was recorded
    assert get_run(client, scene.run["id"])["state"] == "running"

    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1
    assert task_of(client, scene.task)["column"] == "done"


# --- a Sync meanwhile; the finish -------------------------------------------------------------


def test_a_sync_that_sees_the_merge_while_the_run_goes_on_finishes_nothing_and_cancels_nothing(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    seen: list[dict] = []

    def sync_meanwhile() -> None:
        sync_and_take_on(client, scene.project["id"])
        seen.append(task_of(client, scene.task))
        seen.append(get_run(client, scene.run["id"]))

    github.after_merge = sync_meanwhile

    done = scene.go()

    assert done["state"] == "completed", done
    assert seen[0]["column"] != "done"
    assert seen[0]["merged_pull_request_url"] is None
    assert seen[1]["state"] == "running"
    final = task_of(client, scene.task)
    assert final["column"] == "done"
    assert final["merged_pull_request_url"] == step_of(done, "merge")["output"]["pull_request"]


def test_a_sync_that_sees_a_closed_issue_while_the_run_goes_on_leaves_the_task_to_the_run(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
    allowed: dict,
) -> None:
    github.open_issue(REPO, 1, "the issue")
    sync_and_take_on(client, project["id"])
    [linked] = [t for t in client.get(f"/api/projects/{project['id']}/board").json()["later"]]
    write_workflow(workflows, "flow", BUILD_GATE_MERGE)
    stand_in_claude.script(claude, **BUILT)
    run = dispatched(
        client,
        linked["id"],
        "flow",
        {"title": "the issue", "body": "", "comments": [], "notes": []},
    )
    run = settle(client, run["id"], "at_gate")
    seen: list[dict] = []

    def close_and_sync() -> None:
        github.close_issue(REPO, 1)  # as GitHub closes the Issue a merged `Closes #1` names
        sync_and_take_on(client, project["id"])
        seen.append(task_of(client, linked))
        seen.append(get_run(client, run["id"]))

    github.after_merge = close_and_sync

    assert answer(client, run["id"], "go").status_code == 200
    done = ended(client, run["id"])

    assert done["state"] == "completed", done
    assert seen[0]["column"] != "done"
    assert seen[1]["state"] == "running"
    sync_and_take_on(client, project["id"])
    assert task_of(client, linked)["column"] == "done"


def test_a_cancel_that_meets_a_merge_github_made_leaves_the_run_cancelled_and_finishes_the_task(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    github.after_merge = lambda: client.post(f"/api/runs/{scene.run['id']}/cancel")

    done = scene.go()

    assert done["state"] == "cancelled", done
    step = step_of(done, "merge")
    assert step["output"]["merge_commit"]
    assert task_of(client, scene.task)["column"] == "done"


def test_a_cancel_before_the_merge_merges_nothing(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    git.during_check = lambda: client.post(f"/api/runs/{scene.run['id']}/cancel")

    done = scene.go()

    assert done["state"] == "cancelled", done
    assert github.writes == []
    assert task_of(client, scene.task)["column"] != "done"


def test_finish_owed_finishes_the_task_of_a_run_that_recorded_a_merge_and_clears_what_is_owed(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    github.after_merge = lambda: setattr(github, "merged_failure", "not now")
    done = scene.go()  # the merge is recorded, but could not be read back: the Task is not done
    assert done["state"] == "completed", done
    assert task_of(client, scene.task)["column"] != "done"
    github.merged_failure = None
    with Session(client.app.state.engine) as db:  # as owed after a restart
        step = db.exec(
            select(Step).where(Step.run_id == scene.run["id"], Step.key == "merge")
        ).one()
        step.finish_owed = True
        db.add(step)
        db.commit()
        step_id = step.id

    assert finish_owed(StepContext(client)) is True

    assert task_of(client, scene.task)["column"] == "done"
    with Session(client.app.state.engine) as db:
        step = db.get(Step, step_id)
        assert step is not None and not step.finish_owed
    assert finish_owed(StepContext(client)) is False


def test_the_apps_look_pays_a_finish_an_ended_run_is_owed(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    github.after_merge = lambda: setattr(github, "merged_failure", "not now")
    done = scene.go()
    assert done["state"] == "completed", done
    github.merged_failure = None
    with Session(client.app.state.engine) as db:
        step = db.exec(
            select(Step).where(Step.run_id == scene.run["id"], Step.key == "merge")
        ).one()
        step.finish_owed = True
        db.add(step)
        db.commit()
    assert task_of(client, scene.task)["column"] != "done"

    client.app.state.runs.look()

    assert task_of(client, scene.task)["column"] == "done"


def test_a_merge_that_could_not_be_read_back_is_left_to_the_next_sync(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    github.after_merge = lambda: setattr(github, "merged_failure", "not now")

    done = scene.go()

    assert done["state"] == "completed", done
    assert task_of(client, scene.task)["column"] != "done"
    github.merged_failure = None
    sync_and_take_on(client, scene.project["id"])
    assert task_of(client, scene.task)["column"] == "done"


def test_a_failed_step_ended_its_run_so_a_sync_acts_as_usual(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    github.merge_pull_request(REPO, scene.branch, 7, head_commit=scene.head, merge_commit="c" * 40)

    sync_and_take_on(client, scene.project["id"])

    assert task_of(client, scene.task)["column"] == "done"


def test_a_chain_the_merge_of_one_task_begins_the_run_waiting_for_it_with_no_sync(
    client: TestClient, workflows: Path, claude: Path, project: dict, allowed: dict
) -> None:
    write_workflow(workflows, "flow", BUILD_THEN_MERGE)
    stand_in_claude.script(claude, sequence=[BUILT, BUILT])
    first = make_task(client, project["id"], "first")
    second = make_task(client, project["id"], "second")
    assert block(client, second["id"], first["id"]).status_code == 200
    held = dispatched(client, second["id"], "flow")
    assert held["state"] == "queued"
    run = dispatched(client, first["id"], "flow")

    ended(client, run["id"])
    second_done = ended(client, held["id"])

    assert second_done["state"] == "completed", second_done
    assert task_of(client, first)["column"] == "done"
    assert task_of(client, second)["column"] == "done"


def test_the_head_to_compare_with_is_the_newest_a_changing_step_left_not_a_reading_ones() -> None:
    from cdeck.workflows.merge_step import accepted_head
    from cdeck.workflows.models import Step

    def step(position: int, type_: str, **fields) -> Step:
        return Step(run_id=1, key=f"s{position}", position=position, type=type_, **fields)

    first = step(0, "agent", end_commit="a" * 40, state="succeeded")
    looking = step(1, "agent", state="succeeded")  # reads only: it leaves no head
    combine = step(2, "combine", state="succeeded", output={"tip": "c" * 40})
    merge = step(3, "merge")

    assert accepted_head([first, looking], merge) == "a" * 40
    assert accepted_head([first, looking, combine], merge) == "c" * 40
    assert accepted_head([looking], merge) is None
    merge.end_commit = "d" * 40  # taken at a Retry
    assert accepted_head([first, looking, combine], merge) == "d" * 40


# --- the Run and the switch are asked again after the push, with waiting off ---------------------


def test_a_cancel_during_the_push_merges_nothing_even_with_waiting_for_checks_off(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    updated(client, scene.project["id"], wait_for_checks=False)
    git.during_push = lambda: client.post(f"/api/runs/{scene.run['id']}/cancel")

    done = scene.go()

    assert done["state"] == "cancelled", done
    assert "merge" not in kinds(github)
    assert task_of(client, scene.task)["column"] != "done"


def test_the_switch_turned_off_during_the_push_merges_nothing_with_waiting_for_checks_off(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    updated(client, scene.project["id"], wait_for_checks=False)
    git.during_push = lambda: updated(client, scene.project["id"], merge_without_you=False)

    done = scene.go()

    assert done["state"] == "completed", done
    assert step_of(done, "merge")["state"] == "skipped"
    assert "merge" not in kinds(github)


def test_a_second_look_during_the_first_ones_push_does_nothing_and_merges_once(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    git.during_push = lambda: client.app.state.runs.look()

    done = scene.go()

    assert done["state"] == "completed", done
    assert kinds(github).count("merge") == 1
    assert len(git.pushed) == 1


# --- a Retry of a Failed Merge step after the Task was merged elsewhere ---------------------------


def test_retry_of_a_failed_merge_step_succeeds_from_the_record_of_a_merged_and_finished_task(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    github.merge_pull_request(REPO, scene.branch, 7, head_commit=scene.head, merge_commit="a" * 40)
    sync_and_take_on(
        client, scene.project["id"]
    )  # a Failed Merge step ended its Run: Sync finishes the Task
    assert task_of(client, scene.task)["column"] == "done"
    asked_before = list(github.writes)

    assert retry_run(client, scene.run["id"]).status_code == 200
    done = ended(client, scene.run["id"])

    assert done["state"] == "completed", done
    step = step_of(done, "merge")
    assert step["state"] == "succeeded"
    assert step["output"]["merge_commit"] == "a" * 40
    assert github.writes == asked_before
    assert task_of(client, scene.task)["column"] == "done"


def test_a_cancelled_run_is_not_retried_on_a_done_task_whose_merge_was_recorded(
    client: TestClient, scene: Scene, github: FakeGitHub, git: FakeGit
) -> None:
    from cdeck.workflows.models import Run

    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    github.merge_pull_request(REPO, scene.branch, 7, head_commit=scene.head, merge_commit="a" * 40)
    sync_and_take_on(client, scene.project["id"])
    assert task_of(client, scene.task)["column"] == "done"
    with Session(client.app.state.engine) as db:  # as if Cancelled when its Task went to Done
        run = db.get(Run, scene.run["id"])
        run.state, run.cancelled_by = "cancelled", "task_done"
        for step in db.exec(select(Step).where(Step.run_id == run.id)):
            if step.state == "failed":
                step.state = "cancelled"
        db.commit()

    response = retry_run(client, scene.run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "task_done")


def _cancelled_at_merge(client: TestClient, scene: Scene, **fields) -> None:
    """Make the Failed Run, as it would be if Cancelled at its Merge step, with `fields` on it."""
    from cdeck.workflows.models import Run

    with Session(client.app.state.engine) as db:
        run = db.get(Run, scene.run["id"])
        run.state, run.cancelled_by = "cancelled", "user"
        for step in db.exec(select(Step).where(Step.run_id == run.id)):
            if step.state == "failed":
                step.state = "cancelled"
                for name, value in fields.items():
                    setattr(step, name, value)
        db.commit()


def test_a_cancelled_merge_step_with_its_merge_recorded_is_not_retried(
    client: TestClient, scene: Scene, git: FakeGit
) -> None:
    from sqlmodel import Session, select

    from cdeck.workflows.models import Step

    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    output = {
        "pull_request": f"https://github.com/{REPO}/pull/7",
        "head": scene.head,
        "method": "squash",
        "merge_commit": "a" * 40,
    }
    _cancelled_at_merge(client, scene, output=output, finish_owed=True)

    response = retry_run(client, scene.run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")
    with Session(client.app.state.engine) as db:
        [step] = db.exec(select(Step).where(Step.run_id == scene.run["id"], Step.type == "merge"))
    assert (step.state, step.output, step.finish_owed) == ("cancelled", output, True)


def test_a_cancelled_merge_step_whose_record_has_no_commit_is_not_retried(
    client: TestClient, scene: Scene, git: FakeGit
) -> None:
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    output = {
        "pull_request": f"https://github.com/{REPO}/pull/7",
        "head": scene.head,
        "method": "squash",
        "merge_commit": None,
    }
    _cancelled_at_merge(client, scene, output=output)  # finish_owed already cleared

    response = retry_run(client, scene.run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "run_not_retryable")


def test_a_cancelled_merge_step_with_nothing_merged_is_retried(
    client: TestClient, scene: Scene, git: FakeGit
) -> None:
    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    _cancelled_at_merge(client, scene)

    assert retry_run(client, scene.run["id"]).status_code == 200


def test_retry_on_a_done_task_stays_refused_where_no_merge_was_recorded(
    client: TestClient, scene: Scene, git: FakeGit
) -> None:
    from helpers import moved

    git.default_clashes[scene.repository.resolve(), scene.branch] = ["a.py"]
    scene.stopped("merge_conflict")
    moved(client, scene.task["id"], "done")

    response = retry_run(client, scene.run["id"])

    assert (response.status_code, response.json()["reason"]) == (409, "task_done")


# --- the head to compare with is the one when the work was applied -----------------------------

ASKING_THEN_MERGE = """\
version: 1
projects: [alpha]
steps:
  - id: build
    type: agent
    prompt: Build it.
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {type: string, enum: [ready, needs_info]}
        comment: {type: string}
    ask: { when: { outcome: [needs_info] }, questions: comment }
  - id: merge
    type: merge
"""


def test_commits_made_while_the_run_is_asking_count_as_the_branch_having_moved(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
    allowed: dict,
) -> None:
    github.add_repo(REPO)
    stand_in_claude.script(
        claude,
        lines=[
            stand_in_claude.init(),
            stand_in_claude.result({"outcome": "needs_info", "comment": "Which one?"}),
        ],
    )
    write_workflow(workflows, "flow", ASKING_THEN_MERGE)
    task = make_task(client, project["id"], "the work")
    run = settle(client, dispatched(client, task["id"], "flow")["id"], "asking")
    git.commit(Path(task_of(client, task)["worktree_path"]))  # a Session committed meanwhile

    reply = client.post(
        f"/api/runs/{run['id']}/asking",
        json={"attempt_id": run["asking"]["attempt_id"], "choice": "carry_on"},
    )
    assert reply.status_code == 200, reply.text
    done = ended(client, run["id"])

    step = step_of(done, "merge")
    assert (step["state"], step["failure_reason"]) == ("failed", "merge_branch_moved"), done
    assert "merge" not in kinds(github)


def test_a_merge_github_took_but_has_not_made_fails_the_step_and_records_nothing_until_a_sync(
    client: TestClient, scene: Scene, github: FakeGitHub
) -> None:
    github.merge_is_queued = True  # a merge queue

    done = scene.go()

    assert done["state"] == "failed", done
    step = step_of(done, "merge")
    assert (step["state"], step["failure_reason"]) == ("failed", "merge_refused"), step

    assert "has not merged" in step["failure_message"]
    assert "merge queue" in step["failure_message"]
    assert task_of(client, scene.task)["column"] != "done"
    assert step_of(get_run(client, scene.run["id"]), "merge")["output"] is None
    # GitHub merges it later: a Sync finishes the Task.
    github.merge_pull_request(REPO, scene.branch, 7, head_commit=scene.head, merge_commit="d" * 40)
    sync_and_take_on(client, scene.project["id"])
    assert task_of(client, scene.task)["column"] == "done"


# --- the Task's Track (ADR-0086) --------------------------------------------------------------


def skipped_for_its_track(done: dict, github: FakeGitHub, git: FakeGit) -> str:
    assert done["state"] == "completed", done
    step = step_of(done, "merge")
    assert step["state"] == "skipped", step
    assert github.writes == [] and git.pushed == []
    return step["skip_reason"]


@pytest.mark.parametrize(
    ("effort", "says"), [("large", "the hold Track"), ("small", None)], ids=["hold", "express"]
)
def test_only_a_task_on_a_track_that_may_merge_is_merged(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
    allowed: dict,
    effort: str,
    says: str | None,
) -> None:
    lanes(client, project["id"])
    write_workflow(workflows, "flow", BUILD_THEN_MERGE)
    stand_in_claude.script(claude, **BUILT)
    task = make_task(client, project["id"], "the work")
    assess(client, task["id"], "technical", effort)

    done = ended(client, dispatched(client, task["id"], "flow")["id"])

    if says is None:
        assert step_of(done, "merge")["state"] == "succeeded", done
        return
    reason = skipped_for_its_track(done, github, git)
    assert f"T-{task['id']} is on {says}" in reason and "Merge it yourself" in reason
    assert task_of(client, task)["column"] != "done"
    assert step_of(done, "say")["state"] == "succeeded"
    # The verdict is judged all the same.
    assert done["merge_verdict"] is not None, done


@pytest.mark.parametrize(
    ("assessment", "says"),
    [(None, "is untriaged"), ("human", "the human Track")],
    ids=["untriaged", "human"],
)
def test_an_untriaged_or_human_task_is_never_merged_whatever_is_ticked(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
    allowed: dict,
    assessment: str | None,
    says: str,
) -> None:
    [_, catch_all] = project_of(client, project["id"])["tracks"]
    assert catch_all["merge_without_you"]
    write_workflow(workflows, "flow", BUILD_THEN_MERGE)
    stand_in_claude.script(claude, **BUILT)
    task = make_task(client, project["id"], "the work")
    if assessment is None:
        assert client.delete(f"/api/tasks/{task['id']}/assessment").status_code == 200
    else:
        assert assess(client, task["id"], assessment).status_code == 200

    done = ended(client, dispatched(client, task["id"], "flow")["id"])

    assert says in skipped_for_its_track(done, github, git)


@pytest.mark.parametrize("how", NO_LONGER)
@pytest.mark.parametrize("when", ["before_the_step", "while_it_is_under_way"])
def test_the_rules_as_they_are_when_the_step_writes_are_what_counts(
    client: TestClient,
    scene: Scene,
    github: FakeGitHub,
    git: FakeGit,
    how: str,
    when: str,
) -> None:
    lanes(client, scene.project["id"])

    def change() -> None:
        no_longer(client, scene.project["id"], how)

    if when == "before_the_step":
        change()
    else:
        git.during_check = change

    skipped_for_its_track(scene.go(), github, git)
