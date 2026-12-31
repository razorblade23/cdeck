"""A Task's Pull request (ADR-0020): when one may be opened, and opening it as a draft."""

import shutil
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from httpx2 import Response
from intake_helpers import sync_and_take_on
from sqlmodel import Session, select
from test_start import started
from test_sync import REPO
from test_tasks import make_task
from worktree_helpers import with_worktree

from cdeck.board.models import Task, utcnow
from cdeck.workflows.models import Attempt, Run, Step

pytestmark = pytest.mark.parallel_sessions(repo=True)


def read(client: TestClient, task_id: int) -> Response:
    return client.get(f"/api/tasks/{task_id}/pull-request")


def state(client: TestClient, task_id: int) -> dict:
    response = read(client, task_id)
    assert response.status_code == 200, response.text
    return response.json()


def stored_url(client: TestClient, project: dict, task_id: int) -> str | None:
    """The link the Task keeps, as the board shows it."""
    board = client.get(f"/api/projects/{project['id']}/board").json()
    [found] = [
        t
        for column in ("now", "next", "later", "done")
        for t in board[column]
        if t["id"] == task_id
    ]
    return found["pull_request_url"]


def open_one(client: TestClient, task_id: int, title: str = "A title", body: str = "") -> Response:
    return client.post(f"/api/tasks/{task_id}/pull-request", json={"title": title, "body": body})


def committed(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict, **extra
) -> tuple[dict, Path]:
    """A Task whose Worktree branch has a commit of its own."""
    task, worktree = with_worktree(client, session_host, project, **extra)
    git.commit(worktree)
    return task, worktree


def add_run(client: TestClient, task: dict, state: str, output: dict | None, kind="agent") -> None:
    """A Run with one succeeded Step, which moved the Task's branch."""
    with Session(client.app.state.engine) as db:
        run = Run(
            task_id=task["id"],
            workflow_id="w",
            workflow_name="w",
            workflow={"steps": []},
            task_title=task["title"],
            state=state,
        )
        db.add(run)
        db.commit()
        step = Step(
            run_id=run.id,
            key="s",
            position=0,
            type=kind,
            definition={"id": "s", "type": kind},
            state="succeeded",
            output=output,
            end_commit="after",
            finished_at=utcnow(),
        )
        db.add(step)
        db.commit()
        branch = db.get(Task, task["id"]).worktree_branch
        db.add(
            Attempt(
                step_id=step.id,
                number=1,
                state="succeeded",
                directory="-",
                limits={},
                refs_before={f"refs/heads/{branch}": "before"},
            )
        )
        db.commit()


def test_an_eligible_task_may_be_given_a_pull_request_with_its_title_filled_in(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, _ = committed(client, session_host, git, project)

    assert state(client, task["id"]) == {
        "available": True,
        "url": None,
        "disabled_reason": None,
        "warning": None,
        "title": "task",
        "body": "",
    }


def test_a_pull_request_is_not_opened_for_a_project_without_a_github_repo(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, _ = committed(client, session_host, git, project)
    client.patch(f"/api/projects/{project['id']}", json={"github_repo": None})

    # Merge by git is offered (ADR-0050), but a Pull request is not opened.
    assert state(client, task["id"])["available"] is True
    assert open_one(client, task["id"]).status_code == 409


def test_a_task_without_a_worktree_branch_is_disabled_with_the_reason(
    client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"])

    found = state(client, task["id"])
    assert found["available"] is True
    assert "no Worktree" in found["disabled_reason"]


def test_a_branch_without_new_commits_is_disabled(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, _ = with_worktree(client, session_host, project)

    assert (
        state(client, task["id"])["disabled_reason"]
        == "The branch has no commits that the default branch lacks."
    )
    assert open_one(client, task["id"]).status_code == 409


def test_a_branch_without_commits_but_with_uncommitted_work_says_so(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task, worktree = with_worktree(client, session_host, project)
    (worktree / "notes.txt").write_text("not committed")

    reason = state(client, task["id"])["disabled_reason"]
    assert "no commits yet" in reason
    assert "uncommitted changes or untracked files" in reason
    assert "Commit it" in reason
    assert open_one(client, task["id"]).status_code == 409


def test_a_gone_worktree_is_disabled(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, worktree = committed(client, session_host, git, project)
    shutil.rmtree(worktree)

    assert "gone" in state(client, task["id"])["disabled_reason"]


def test_an_unfinished_run_disables_it(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, _ = committed(client, session_host, git, project)
    add_run(client, task, "running", None)

    assert "unfinished Run" in state(client, task["id"])["disabled_reason"]
    assert open_one(client, task["id"]).status_code == 409


def test_a_finished_run_does_not(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, _ = committed(client, session_host, git, project)
    add_run(client, task, "completed", None)

    assert state(client, task["id"])["disabled_reason"] is None


def test_uncommitted_files_only_warn(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, worktree = committed(client, session_host, git, project)
    (worktree / "notes.txt").write_text("not committed")

    found = state(client, task["id"])
    assert found["disabled_reason"] is None
    assert "uncommitted" in found["warning"]
    assert open_one(client, task["id"]).status_code == 200


def test_opening_pushes_the_branch_and_opens_a_draft_against_github(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    task, worktree = committed(client, session_host, git, project)
    branch = git.branch_of(worktree)

    response = open_one(client, task["id"], "Edited title", "Edited body")

    assert response.status_code == 200, response.text
    url = response.json()["url"]
    assert git.pushed == [(str(worktree.resolve()), branch)]
    assert github.writes == [
        ("create_draft_pull_request", REPO, branch, "Edited title", "Edited body")
    ]
    assert github.open_pull_request(REPO, branch) == url
    # The Task keeps the link, nothing else moves.
    assert stored_url(client, project, task["id"]) == url
    assert client.get(f"/api/projects/{project['id']}/board").json()["now"][0]["id"] == task["id"]
    assert [write[0] for write in github.writes] == ["create_draft_pull_request"]


def test_a_branch_that_has_a_pull_request_on_github_gets_no_second_one(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    task, worktree = committed(client, session_host, git, project)
    url = github.open_pull_request_on(REPO, git.branch_of(worktree))

    assert state(client, task["id"])["url"] == url
    response = open_one(client, task["id"])

    assert response.json()["url"] == url
    assert git.pushed == []
    assert github.writes == []


def test_the_stored_link_is_dropped_once_github_shows_none(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    task, worktree = committed(client, session_host, git, project)
    branch = git.branch_of(worktree)
    github.open_pull_request_on(REPO, branch)
    state(client, task["id"])
    github.close_pull_request(REPO, branch)

    assert state(client, task["id"])["url"] is None
    assert stored_url(client, project, task["id"]) is None


def test_a_linked_tasks_body_closes_its_issue_and_holds_the_summary(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    github.open_issue(REPO, 5, "Fix the bug")
    sync_and_take_on(client, project["id"])
    board = client.get(f"/api/projects/{project['id']}/board").json()
    [linked] = [t for t in board["next"] + board["later"] if t["issue_number"] == 5]

    started(client, linked["id"])
    session_host.end(linked["id"])
    git.commit(Path(session_host.launches[-1].working_dir))
    add_run(client, linked, "completed", {"summary": "Fixed it."})

    found = state(client, linked["id"])

    assert found["title"] == "Fix the bug"
    assert found["body"] == "Closes #5\n\nFixed it."


def test_the_summary_is_never_a_combine_steps_which_an_agent_may_have_resolved_for(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    github.open_issue(REPO, 5, "Fix the bug")
    sync_and_take_on(client, project["id"])
    board = client.get(f"/api/projects/{project['id']}/board").json()
    [linked] = [t for t in board["next"] + board["later"] if t["issue_number"] == 5]
    started(client, linked["id"])
    session_host.end(linked["id"])
    git.commit(Path(session_host.launches[-1].working_dir))
    add_run(client, linked, "completed", {"summary": "Fixed it."})
    add_run(client, linked, "completed", {"summary": "Resolved a.txt."}, kind="combine")

    assert state(client, linked["id"])["body"] == "Closes #5\n\nFixed it."


def test_a_run_whose_output_has_no_summary_leaves_only_closes(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    project: dict,
) -> None:
    task, _ = committed(client, session_host, git, project)
    add_run(client, task, "completed", {"outcome": "done"})

    assert state(client, task["id"])["body"] == ""


def entry(index: int, number: int, title: str) -> dict:
    return {
        "index": index,
        "task_id": 100 + index,
        "run_id": 200 + index,
        "issue_number": number,
        "title": title,
    }


def combined_parent(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    left_out: list[dict],
    **more: object,
) -> dict:
    """A Linked Parent Task (issue 5) whose latest Run summarised, then Combined two Sub-issues."""
    github.open_issue(REPO, 5, "Parent work")
    sync_and_take_on(client, project["id"])
    board = client.get(f"/api/projects/{project['id']}/board").json()
    [parent] = [t for t in board["next"] + board["later"] if t["issue_number"] == 5]
    started(client, parent["id"])
    session_host.end(parent["id"])
    git.commit(Path(session_host.launches[-1].working_dir))
    add_run(client, parent, "completed", {"summary": "Reviewed the stack."})
    output = {
        "combined": [entry(0, 7, "First part"), entry(1, 9, "Second part")],
        "left_out": left_out,
        "branch": "cdeck/combined",
        "tip": "abc",
        **more,
    }
    with Session(client.app.state.engine) as db:
        run = db.exec(select(Run).where(Run.task_id == parent["id"])).one()
        db.add(
            Step(
                run_id=run.id,
                key="c",
                position=1,
                type="combine",
                state="succeeded",
                output=output,
            )
        )
        db.commit()
    return parent


def test_a_combined_parents_body_closes_every_combined_issue(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    parent = combined_parent(
        client, session_host, git, github, project, [entry(2, 11, "Third part")]
    )

    assert state(client, parent["id"])["body"] == (
        "Closes #5\nCloses #7\nCloses #9\n\n"
        "Combined Child Tasks:\n- #7 First part\n- #9 Second part\n\n"
        "Not included:\n- #11 Third part\n\n"
        "Reviewed the stack."
    )


def test_a_child_task_without_an_issue_is_listed_by_its_number_and_one_that_is_gone_is_skipped(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    gone = {"index": 3, "task_id": None, "run_id": None, "issue_number": None, "title": None}
    untracked = {**entry(2, 0, "Loose part"), "issue_number": None, "task_number": 12}
    # From before outputs held numbers: looked up by the id, and the Task is not there.
    unnumbered = {**entry(3, 0, "Lost part"), "issue_number": None}
    parent = combined_parent(
        client, session_host, git, github, project, [untracked, unnumbered, gone]
    )

    assert (
        "Not included:\n- T-12 Loose part\n- Lost part\n\n" in state(client, parent["id"])["body"]
    )


def test_a_combine_that_left_nothing_out_has_no_not_included_list(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    parent = combined_parent(client, session_host, git, github, project, [])

    body = state(client, parent["id"])["body"]

    assert "Not included" not in body
    assert body == (
        "Closes #5\nCloses #7\nCloses #9\n\n"
        "Combined Child Tasks:\n- #7 First part\n- #9 Second part\n\n"
        "Reviewed the stack."
    )


def test_the_conflicts_an_agent_resolved_are_listed_with_their_branches_and_files(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    def resolution(of: dict, files: list[str], other_files: list[str]) -> dict:
        branches = {"child_branch": f"cdeck/{of['index']}", "branch": "cdeck/combined"}
        return {**of, **branches, "files": files, "other_files": other_files, "merge_commit": "d"}

    resolved = [
        resolution(entry(0, 7, "First part"), ["a.txt", "b/c.txt"], []),
        resolution(entry(1, 9, "Second part"), ["a.txt"], ["d.txt"]),
    ]
    parent = combined_parent(client, session_host, git, github, project, [], resolved=resolved)

    assert state(client, parent["id"])["body"] == (
        "Closes #5\nCloses #7\nCloses #9\n\n"
        "Combined Child Tasks:\n- #7 First part\n- #9 Second part\n\n"
        "Conflicts resolved by an Agent:\n"
        "- `cdeck/0` onto `cdeck/combined`: `a.txt`, `b/c.txt`\n"
        "- `cdeck/1` onto `cdeck/combined`: `a.txt`; also changed `d.txt`\n\n"
        "Reviewed the stack."
    )


def test_a_combine_with_no_conflict_resolved_says_nothing_of_any(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    parent = combined_parent(client, session_host, git, github, project, [], resolved=[])

    assert "Conflicts" not in state(client, parent["id"])["body"]


def test_a_combined_parents_pull_request_is_a_draft_pushed_without_forcing(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    parent = combined_parent(client, session_host, git, github, project, [])
    body = state(client, parent["id"])["body"]
    branch = git.branch_of(Path(session_host.launches[-1].working_dir))

    response = open_one(client, parent["id"], title="Parent work", body=body)

    assert response.status_code == 200, response.text
    assert [pushed[1] for pushed in git.pushed] == [branch]
    assert github.writes == [("create_draft_pull_request", REPO, branch, "Parent work", body)]


def test_a_push_that_fails_opens_nothing(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    task, _ = committed(client, session_host, git, project)
    git.push_failure = "rejected: non-fast-forward"

    response = open_one(client, task["id"])

    assert response.status_code == 409
    assert response.json()["reason"] == "push_failed"
    assert "non-fast-forward" in response.json()["message"]
    assert github.writes == []
    assert state(client, task["id"])["url"] is None


def test_a_github_failure_is_shown_and_stores_nothing(
    client: TestClient,
    session_host: FakeSessionHost,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
) -> None:
    task, _ = committed(client, session_host, git, project)
    github.pull_request_failure = "Validation failed"

    response = open_one(client, task["id"])

    assert response.status_code == 502
    assert "Validation failed" in response.text
    assert state(client, task["id"])["url"] is None


def test_an_empty_title_is_refused(
    client: TestClient, session_host: FakeSessionHost, git: FakeGit, project: dict
) -> None:
    task, _ = committed(client, session_host, git, project)

    assert open_one(client, task["id"], "  ").status_code == 422
    assert git.pushed == []
