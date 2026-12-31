"""A blocker in Done whose branch is not merged keeps holding a waiting Run, unless you put it in
Done yourself (ADR-0040). The Blocked marker is unchanged.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from intake_helpers import sync_and_take_on
from run_helpers import dispatched, get_run
from test_blockers import block
from test_sync import REPO
from test_tasks import make_task
from test_wip import into_now
from workflow_helpers import write_workflow
from worktree_helpers import run_once, updated

from cdeck.board.sync import BackgroundSync, sync_in_background
from cdeck.git import GitError

pytestmark = pytest.mark.parallel_sessions(repo=True)

AGENT = {"X-Cdeck-Author": "agent"}
GATE = (
    "version: 1\nprojects: [{project}]\nsteps:\n  - id: ask\n    type: gate\n    message: Go?\n"
    "    answers: [go, no]\n"
)


@pytest.fixture(autouse=True)
def the_repo_exists(github: FakeGitHub) -> None:
    github.add_repo(REPO)


@pytest.fixture(autouse=True)
def a_workflow(workflows: Path, project: dict) -> None:
    write_workflow(workflows, "go", GATE.format(project=project["name"]))


def with_commits(
    client: TestClient,
    git: FakeGit,
    host: FakeSessionHost,
    project: dict,
    title: str = "blocker",
    commits: bool = True,
) -> dict:
    """A Task in Later with a Worktree, so a branch, with a commit of its own unless not wanted."""
    task = make_task(client, project["id"], title)
    worktree = run_once(client, host, task["id"])
    if commits:
        git.commit(worktree)
    moved(client, task["id"], "later")
    return client.get(f"/api/tasks/{task['id']}").json()


def waiting_on(client: TestClient, blocker: dict, project: dict) -> tuple[dict, dict]:
    """A Task blocked by `blocker`, and its Run, Dispatched and waiting."""
    task = make_task(client, project["id"], "next up")
    assert block(client, task["id"], blocker["id"]).status_code == 200
    return task, dispatched(client, task["id"], "go")


def finish(client: TestClient, task_id: int, **kwargs) -> dict:
    response = client.post(f"/api/tasks/{task_id}/finish", json={}, **kwargs)
    if response.status_code == 409 and response.json()["reason"] == "queued_runs":
        # Your own finish asks first when it would start a Queued Run: confirm those Runs.
        answered = [run["id"] for run in response.json()["runs"]]
        response = client.post(
            f"/api/tasks/{task_id}/finish", json={"runs_answered": answered}, **kwargs
        )
    assert response.status_code == 200, response.text
    return response.json()


def looked(client: TestClient, run_id: int) -> dict:
    client.app.state.runs.look()
    return get_run(client, run_id)


def held(run: dict) -> list[tuple[int, str]]:
    return [(h["id"], h["state"]) for h in run["held_by"]]


def merge_in_git(git: FakeGit, project: dict, task: dict) -> None:
    repository = Path(project["working_dir"])
    git.merge_into_default(repository, git.branches_of(repository)[task["worktree_branch"]])


def test_a_blocker_an_agent_finished_holds_the_run_while_its_branch_is_unmerged(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    task, run = waiting_on(client, blocker, project)
    assert held(run) == [(blocker["id"], "open")]

    finish(client, blocker["id"], headers=AGENT)

    after = looked(client, run["id"])
    assert after["state"] == "queued" and after["queued_for"] == "task_blocked"
    assert held(after) == [(blocker["id"], "unmerged")]
    assert client.get(f"/api/tasks/{task['id']}").json()["blocked"] is False


def test_a_branch_merged_in_git_frees_the_run_after_the_next_sync(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)
    finish(client, blocker["id"], headers=AGENT)
    assert looked(client, run["id"])["queued_for"] == "task_blocked"

    merge_in_git(git, project, blocker)
    assert looked(client, run["id"])["queued_for"] == "task_blocked"  # a look asks git nothing
    sync_and_take_on(client, project["id"])

    assert looked(client, run["id"])["state"] == "at_gate"


def test_the_observer_never_asks_git(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)
    finish(client, blocker["id"], headers=AGENT)
    asked: list[str] = []
    real = git.default_base
    monkeypatch.setattr(git, "default_base", lambda d: asked.append(d) or real(d))

    for _ in range(3):
        looked(client, run["id"])

    assert asked == []


def test_a_project_with_no_repo_checks_git_on_the_same_interval(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    updated(client, project["id"], github_repo=None)
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)
    finish(client, blocker["id"], headers=AGENT)
    merge_in_git(git, project, blocker)
    assert looked(client, run["id"])["queued_for"] == "task_blocked"

    app = client.app.state
    background = BackgroundSync(app.engine, app.github, app.session_host, app.git, lambda: None)
    sync_in_background(background, project["id"])  # what the timer does for each Project

    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_squash_merged_pull_request_frees_the_run_though_git_shows_nothing(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)
    github.merge_pull_request(REPO, blocker["worktree_branch"], 7, merge_commit="a" * 40)

    sync_and_take_on(client, project["id"])  # moves it to Done, as its Pull request was merged

    done = client.get(f"/api/tasks/{blocker['id']}").json()
    assert done["column"] == "done"
    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_pull_request_merged_before_the_task_last_left_done_does_not_count(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    blocker = with_commits(client, git, session_host, project)
    github.merge_pull_request(REPO, blocker["worktree_branch"], 8)
    sync_and_take_on(client, project["id"])
    assert client.get(f"/api/tasks/{blocker['id']}").json()["column"] == "done"
    moved(client, blocker["id"], "later")
    _, run = waiting_on(client, blocker, project)

    finish(client, blocker["id"], headers=AGENT)

    after = looked(client, run["id"])
    assert after["queued_for"] == "task_blocked"
    assert held(after) == [(blocker["id"], "unmerged")]


def test_a_closed_issue_leaves_its_task_unmerged(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
) -> None:
    github.open_issue(REPO, 5, "linked")
    sync_and_take_on(client, project["id"])
    [blocker] = client.get(f"/api/projects/{project['id']}/board").json()["later"]
    worktree = run_once(client, session_host, blocker["id"])
    git.commit(worktree)
    moved(client, blocker["id"], "later")
    _, run = waiting_on(client, blocker, project)

    github.close_issue(REPO, 5)
    sync_and_take_on(client, project["id"])

    assert client.get(f"/api/tasks/{blocker['id']}").json()["column"] == "done"
    assert held(looked(client, run["id"])) == [(blocker["id"], "unmerged")]


def asks_to_start(response, run: dict) -> None:
    """The act was refused until you confirm starting the Run, which it would free."""
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "queued_runs"
    assert [(r["id"], r["effect"]) for r in response.json()["runs"]] == [(run["id"], "start")]


def test_your_move_to_done_asks_then_frees_the_run(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    task, run = waiting_on(client, blocker, project)
    to_done = {"column": "done", "position": 99}

    asks_to_start(client.post(f"/api/tasks/{blocker['id']}/move", json=to_done), run)
    assert client.get(f"/api/tasks/{blocker['id']}").json()["column"] == "later"
    assert looked(client, run["id"])["state"] == "queued"

    answered = {**to_done, "runs_answered": [run["id"]]}
    response = client.post(f"/api/tasks/{blocker['id']}/move", json=answered)

    assert response.status_code == 200, response.text
    assert looked(client, run["id"])["state"] == "at_gate"


def test_your_finish_from_a_page_asks_then_frees_the_run_and_an_agents_does_not(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)

    asks_to_start(client.post(f"/api/tasks/{blocker['id']}/finish", json={}), run)
    response = client.post(
        f"/api/tasks/{blocker['id']}/finish", json={"runs_answered": [run["id"]]}
    )  # no header: it is you

    assert response.status_code == 200, response.text
    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_swap_to_done_asks_then_frees_the_run(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    _, run = waiting_on(client, blocker, project)
    others = [make_task(client, project["id"], name)["id"] for name in ("x", "y")]
    moved(client, blocker["id"], "now")
    moved(client, others[0], "now")
    swap = {"swap_out_task_id": blocker["id"], "swap_destination": "done"}

    asks_to_start(into_now(client, others[1], **swap), run)
    assert client.get(f"/api/tasks/{blocker['id']}").json()["column"] == "now"

    response = into_now(client, others[1], **swap, runs_answered=[run["id"]])

    assert response.status_code == 200, response.text
    assert client.get(f"/api/tasks/{blocker['id']}").json()["column"] == "done"
    assert looked(client, run["id"])["state"] == "at_gate"


def test_leaving_done_clears_your_move(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    moved(client, blocker["id"], "done")
    moved(client, blocker["id"], "later")
    _, run = waiting_on(client, blocker, project)

    finish(client, blocker["id"], headers=AGENT)

    assert held(looked(client, run["id"])) == [(blocker["id"], "unmerged")]


def test_a_blocker_with_no_branch_frees_the_run_once_in_done(
    client: TestClient, project: dict
) -> None:
    blocker = make_task(client, project["id"], "no code")
    _, run = waiting_on(client, blocker, project)

    finish(client, blocker["id"], headers=AGENT)

    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_branch_without_commits_of_its_own_frees_the_run_once_in_done(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project, commits=False)
    _, run = waiting_on(client, blocker, project)

    finish(client, blocker["id"], headers=AGENT)

    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_branch_that_is_gone_stays_unmerged(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    git.delete_branch(Path(project["working_dir"]), blocker["worktree_branch"])
    _, run = waiting_on(client, blocker, project)

    finish(client, blocker["id"], headers=AGENT)

    assert held(looked(client, run["id"])) == [(blocker["id"], "unmerged")]


def test_a_run_dispatched_when_only_the_merge_is_missing_waits_and_the_sheet_says_so(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    finish(client, blocker["id"], headers=AGENT)
    task = make_task(client, project["id"], "after")
    assert block(client, task["id"], blocker["id"]).status_code == 200
    assert client.get(f"/api/tasks/{task['id']}").json()["blocked"] is False

    sheet = client.get(f"/api/tasks/{task['id']}/workflows/go/sheet")
    assert sheet.status_code == 200, sheet.text
    assert [(h["id"], h["state"]) for h in sheet.json()["held_by"]] == [(blocker["id"], "unmerged")]
    run = dispatched(client, task["id"], "go")
    assert run["queued_for"] == "task_blocked" and run["steps"] == []
    assert looked(client, run["id"])["queued_for"] == "task_blocked"


def test_a_run_dispatched_over_a_merged_blocker_in_git_starts_at_once(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    finish(client, blocker["id"], headers=AGENT)
    merge_in_git(git, project, blocker)
    task = make_task(client, project["id"], "after")
    assert block(client, task["id"], blocker["id"]).status_code == 200

    run = dispatched(client, task["id"], "go")  # git is asked before it begins, so no look needed

    assert run["state"] == "at_gate" and run["queued_for"] is None


def test_commits_after_an_agents_finish_make_the_blocker_unmerged_again(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project, commits=False)
    finish(client, blocker["id"], headers=AGENT)  # the check finds the branch merged: no commits
    git.commit_on_branch(Path(project["working_dir"]), blocker["worktree_branch"])
    task = make_task(client, project["id"], "after")
    assert block(client, task["id"], blocker["id"]).status_code == 200

    run = dispatched(client, task["id"], "go")

    assert held(run) == [(blocker["id"], "unmerged")]
    assert looked(client, run["id"])["queued_for"] == "task_blocked"


def test_a_check_that_cannot_read_git_or_finds_the_branch_gone_keeps_the_answer(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocker = with_commits(client, git, session_host, project, commits=False)
    finish(client, blocker["id"], headers=AGENT)
    first = make_task(client, project["id"], "first")
    assert block(client, first["id"], blocker["id"]).status_code == 200
    assert held(dispatched(client, first["id"], "go")) == []  # git is asked now: found merged
    task = make_task(client, project["id"], "after")
    assert block(client, task["id"], blocker["id"]).status_code == 200

    def unreadable(directory: str) -> dict[str, str]:
        raise GitError("no git")

    with monkeypatch.context() as unreadable_git:
        unreadable_git.setattr(git, "refs", unreadable)
        assert held(dispatched(client, task["id"], "go")) == []  # unreadable: still merged

    git.delete_branch(Path(project["working_dir"]), blocker["worktree_branch"])
    other = make_task(client, project["id"], "also")
    assert block(client, other["id"], blocker["id"]).status_code == 200

    assert held(dispatched(client, other["id"], "go")) == []  # gone: still merged


def test_a_trigger_starts_at_once_when_the_blocker_is_merged_in_git_but_not_yet_checked(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    project: dict,
    workflows: Path,
) -> None:
    write_workflow(
        workflows,
        "trig",
        "version: 1\nname: trig\nprojects: [{project}]\ntrigger: {{label: needs-triage}}\n"
        "steps:\n  - id: ask\n    type: gate\n    message: Go?\n    answers: [go, no]\n".format(
            project=project["name"]
        ),
    )
    blocker = with_commits(client, git, session_host, project)
    finish(client, blocker["id"], headers=AGENT)
    merge_in_git(git, project, blocker)
    task = make_task(client, project["id"], "after")
    assert block(client, task["id"], blocker["id"]).status_code == 200

    response = client.post(f"/api/tasks/{task['id']}/labels", json={"name": "needs-triage"})
    assert response.status_code in (200, 201), response.text

    [run] = client.get(f"/api/tasks/{task['id']}/runs").json()
    assert get_run(client, run["id"])["state"] == "at_gate"


def test_the_interval_check_of_a_project_with_no_repo_tells_pages_only_when_it_found_something(
    client: TestClient, project: dict
) -> None:
    updated(client, project["id"], github_repo=None)
    calls: list[int] = []
    app = client.app.state
    background = BackgroundSync(
        app.engine, app.github, app.session_host, app.git, lambda: calls.append(1)
    )

    sync_in_background(background, project["id"])

    assert calls == []


def test_an_agents_finish_asks_git_nothing_while_no_run_waits_for_the_task(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    asked: list[str] = []
    for name in ("refs", "default_base"):
        original = getattr(git, name)

        def watching(*args, _name=name, _original=original):
            asked.append(_name)
            return _original(*args)

        setattr(git, name, watching)

    finish(client, blocker["id"], headers=AGENT)

    assert asked == []


def test_removing_another_link_of_a_run_an_unmerged_blocker_holds_asks_nothing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    task, run = waiting_on(client, blocker, project)
    other = make_task(client, project["id"], "open one")
    assert block(client, task["id"], other["id"]).status_code == 200
    finish(client, blocker["id"], headers=AGENT)

    removed = client.delete(f"/api/tasks/{task['id']}/blockers/{other['id']}")

    assert removed.status_code == 200, removed.text
    after = looked(client, run["id"])
    assert after["state"] == "queued"
    assert held(after) == [(blocker["id"], "unmerged")]


def test_deleting_another_blocker_of_a_run_an_unmerged_blocker_holds_asks_nothing(
    client: TestClient, git: FakeGit, session_host: FakeSessionHost, project: dict
) -> None:
    blocker = with_commits(client, git, session_host, project)
    task, run = waiting_on(client, blocker, project)
    other = make_task(client, project["id"], "open one")
    assert block(client, task["id"], other["id"]).status_code == 200
    finish(client, blocker["id"], headers=AGENT)

    deleted = client.delete(f"/api/tasks/{other['id']}")

    assert deleted.status_code == 204, deleted.text
    after = looked(client, run["id"])
    assert after["state"] == "queued"
    assert held(after) == [(blocker["id"], "unmerged")]
