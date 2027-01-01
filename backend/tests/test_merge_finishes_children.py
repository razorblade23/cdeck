"""Merging the Pull request of a Parent Task's branch finishes the Child Tasks whose work a Combine
step put on it, and then the Parent Task if none is left open (ADR-0036, ADR-0037).
"""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
import stand_in_claude
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatch, dispatched, get_run, retry_run
from sqlmodel import Session
from test_background_merge import Held, refused, working
from test_blockers import block
from test_combine_steps import combining, ended, go, step_of
from test_delegate_steps import CHILD, children_commit, children_of  # noqa: F401
from test_merge_by_hand import press
from test_projects import make_project
from test_run_children import BUILT, begin, family, label, plan_of
from test_sync import REPO, sync
from test_tasks import make_task
from test_unmerged_blockers import AGENT, GATE, finish, looked
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.board.models import utcnow
from cdeck.workflows.models import Run, Step


@pytest.fixture
def project(client: TestClient, tmp_path: Path, workflows: Path, github: FakeGitHub) -> dict:
    github.add_repo(REPO)
    found = make_project(client, tmp_path, "mine", github_repo=REPO)
    write_workflow(workflows, "child", CHILD)
    return updated(client, found["id"], parallel_sessions=True)


def task_of(client: TestClient, task: dict) -> dict:
    return client.get(f"/api/tasks/{task['id']}").json()


def columns(client: TestClient, *tasks: dict) -> list[str]:
    return [task_of(client, t)["column"] for t in tasks]


def run_children(client: TestClient, parent: dict, claude: Path, count: int) -> dict:
    stand_in_claude.script(claude, sequence=[BUILT] * count)
    started = begin(client, parent["id"], plan_of(client, parent["id"]))
    assert started.status_code == 201, started.text
    done = ended(client, started.json()["id"])
    assert done["state"] == "completed", done
    return done


def merge(client: TestClient, github: FakeGitHub, git: FakeGit, tmp_path: Path, parent: dict, **k):
    """Merge a Pull request of the Parent Task's branch whose head is the branch's tip."""
    branch = task_of(client, parent)["worktree_branch"]
    head = git.branches_of(tmp_path)[branch]
    url = github.merge_pull_request(REPO, branch, 90, head_commit=head, **k)
    return url


def test_the_merge_finishes_the_combined_children_and_then_the_parent(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None, 0)
    run_children(client, parent, claude, 2)
    url = merge(client, github, git, tmp_path, parent)

    assert sync(client, project["id"])["last_error"] is None

    assert columns(client, *kids, parent) == ["done", "done", "done"]
    assert task_of(client, kids[0])["merged_pull_request_url"] == url
    assert task_of(client, parent)["merged_pull_request_url"] == url
    assert task_of(client, parent)["finished_at"] is not None


def test_a_child_made_later_stays_open_and_so_does_the_parent_which_keeps_its_note(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None, None)
    run_children(client, parent, claude, 2)
    later = make_task(client, project["id"], "added later", parent_id=parent["id"])
    url = merge(client, github, git, tmp_path, parent)

    sync(client, project["id"])

    assert columns(client, *kids, later, parent) == [
        "done",
        "done",
        later["column"],
        parent["column"],
    ]
    assert task_of(client, parent)["merged_pull_request_url"] == url
    assert task_of(client, later)["merged_pull_request_url"] is None


def test_a_child_that_left_done_after_the_merge_stays_open(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None, None)
    run_children(client, parent, claude, 2)
    moved(client, kids[0]["id"], "done")
    moved(client, kids[0]["id"], "later")
    # Merged before the child was reopened.
    url = merge(client, github, git, tmp_path, parent, merged_at=utcnow() - timedelta(seconds=1))
    assert url

    sync(client, project["id"])

    assert task_of(client, kids[0])["column"] == "later"
    assert task_of(client, kids[1])["column"] == "done"
    assert task_of(client, parent)["column"] != "done"


def test_a_child_combined_after_the_merge_is_not_finished_by_it(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None)
    run_children(client, parent, claude, 1)
    branch = task_of(client, parent)["worktree_branch"]
    # The Pull request was merged at a commit the combined work is not part of.
    earlier = git.default_base(str(tmp_path))
    github.merge_pull_request(REPO, branch, 91, head_commit=earlier)

    sync(client, project["id"])

    assert columns(client, kids[0])[0] != "done"
    assert task_of(client, parent)["column"] != "done"


def test_without_the_commits_the_time_of_the_combine_is_compared_with_the_merge(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None)
    run_children(client, parent, claude, 1)
    branch = task_of(client, parent)["worktree_branch"]
    # Merged when the Parent Task was made: before its work was combined.
    made = datetime.fromisoformat(parent["created_at"])
    github.merge_pull_request(REPO, branch, 92, created_at=made, merged_at=made)

    sync(client, project["id"])

    assert task_of(client, kids[0])["column"] != "done"

    github.merge_pull_request(REPO, branch, 93)  # now: after the combine

    sync(client, project["id"])

    assert columns(client, kids[0], parent) == ["done", "done"]


def test_work_combined_in_more_than_one_run_is_finished_by_the_one_merge(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    claude: Path,
) -> None:
    parent, [first] = family(client, project, None)
    run_children(client, parent, claude, 1)
    second = make_task(client, project["id"], "second round", body="More.", parent_id=parent["id"])
    label(client, second["id"])
    run_children(client, parent, claude, 1)
    merge(client, github, git, tmp_path, parent)

    sync(client, project["id"])

    assert columns(client, first, second, parent) == ["done", "done", "done"]


def test_a_breakdown_is_finished_the_same_way(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    github.add_repo(REPO)
    run = combining(client, tmp_path, workflows, claude)
    project = client.get(f"/api/tasks/{run['task_id']}").json()
    updated(client, project["project_id"], github_repo=REPO)
    go(client, run)
    done = ended(client, run["id"])
    assert done["state"] == "completed", done
    kids = [
        c["task_id"] for c in step_of(get_run(client, done["id"]), "combine")["output"]["combined"]
    ]
    parent = {"id": done["task_id"]}
    assert kids
    merge(client, github, git, tmp_path, parent)

    sync(client, project["id"])

    assert [client.get(f"/api/tasks/{k}").json()["column"] for k in kids] == ["done"] * len(kids)
    assert task_of(client, parent)["column"] == "done"


def test_a_parent_tasks_merge_frees_a_run_waiting_on_a_child_an_agent_finished(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None, None)
    run_children(client, parent, claude, 2)
    write_workflow(workflows, "go", GATE.format(project=project["name"]))
    finish(client, kids[0]["id"], headers=AGENT)  # in Done, its work in the Parent Task's branch
    waiting = make_task(client, project["id"], "next up")
    assert block(client, waiting["id"], kids[0]["id"]).status_code == 200
    run = dispatched(client, waiting["id"], "go")
    assert looked(client, run["id"])["queued_for"] == "task_blocked"
    merge(client, github, git, tmp_path, parent)

    sync(client, project["id"])

    assert looked(client, run["id"])["state"] == "at_gate"
    assert task_of(client, kids[0])["merged_pull_request_url"] is None  # nothing else recorded


def test_a_merge_seen_for_a_parent_task_in_done_finishes_nothing_below_it(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None, None)
    run_children(client, parent, claude, 2)
    write_workflow(workflows, "go", GATE.format(project=project["name"]))
    branch = task_of(client, parent)["worktree_branch"]  # not shown once it is in Done
    for task in (*kids, parent):
        finish(client, task["id"], headers=AGENT)
    moved(client, kids[1]["id"], "later")  # reopened, under a Parent Task that stays in Done
    waiting = make_task(client, project["id"], "next up")
    assert block(client, waiting["id"], kids[0]["id"]).status_code == 200
    run = dispatched(client, waiting["id"], "go")
    finished_at = task_of(client, parent)["finished_at"]
    github.merge_pull_request(REPO, branch, 90, head_commit=git.branches_of(tmp_path)[branch])

    sync(client, project["id"])

    assert columns(client, *kids, parent) == ["done", "later", "done"]
    assert task_of(client, parent)["finished_at"] == finished_at
    assert looked(client, run["id"])["state"] == "at_gate"


def test_merging_a_combined_parents_pull_request_finishes_its_combined_children(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None, 0)
    run_children(client, parent, claude, 2)

    response = press(client, parent["id"])

    assert response.status_code == 200, response.text
    assert [task_of(client, t)["column"] for t in (*kids, parent)] == ["done"] * 3
    url = response.json()["url"]
    assert task_of(client, kids[0])["merged_pull_request_url"] == url
    before = [task_of(client, t) for t in (*kids, parent)]
    sync(client, project["id"])
    assert [task_of(client, t) for t in (*kids, parent)] == before


def test_a_child_whose_run_has_a_merge_step_holding_leaves_the_whole_merge_to_a_later_sync(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None, None)
    run_children(client, parent, claude, 2)
    with Session(client.app.state.engine) as db:  # a Run of its own on a Child Task, mid-merge
        run = Run(
            task_id=kids[0]["id"],
            workflow_id="w",
            workflow_name="w",
            workflow={"steps": [{"id": "merge", "type": "merge"}]},
            task_title="child",
            state="running",
        )
        db.add(run)
        db.commit()
        db.add(Step(run_id=run.id, key="merge", position=0, type="merge", state="running"))
        db.commit()
        run_id = run.id
    url = merge(client, github, git, tmp_path, parent)

    sync(client, project["id"])

    assert task_of(client, kids[1])["column"] != "done"
    assert task_of(client, parent)["column"] != "done"
    assert task_of(client, parent)["merged_pull_request_url"] is None
    assert task_of(client, kids[1])["merged_pull_request_url"] is None

    with Session(client.app.state.engine) as db:  # its Run ended
        db.get(Run, run_id).state = "cancelled"
        db.commit()
    sync(client, project["id"])

    assert columns(client, *kids, parent) == ["done", "done", "done"]
    assert task_of(client, parent)["merged_pull_request_url"] == url


def test_a_local_merge_of_a_parent_task_finishes_the_combined_children_and_then_the_parent(
    client: TestClient, project: dict, git: FakeGit, claude: Path
) -> None:
    parent, kids = family(client, project, None, 0)
    run_children(client, parent, claude, 2)
    updated(client, project["id"], github_repo=None)  # no GitHub repo: Merge is made with git

    response = press(client, parent["id"])

    assert response.status_code == 200, response.text
    assert (response.json()["finished"], response.json()["url"]) == (True, None)
    assert columns(client, *kids, parent) == ["done", "done", "done"]
    assert len(git.local_merges) == 1


def test_a_local_merge_of_a_parent_task_with_a_child_left_open_is_merged_not_finished(
    client: TestClient, project: dict, git: FakeGit, claude: Path
) -> None:
    parent, kids = family(client, project, None, None)
    run_children(client, parent, claude, 2)
    later = make_task(client, project["id"], "added later", parent_id=parent["id"])
    updated(client, project["id"], github_repo=None)

    response = press(client, parent["id"])

    assert response.status_code == 200, response.text
    assert response.json()["finished"] is False
    assert "Child Tasks that are not done" in response.json()["note"]
    assert columns(client, *kids) == ["done", "done"]
    assert task_of(client, later)["column"] != "done"
    assert task_of(client, parent)["column"] != "done"
    assert len(git.local_merges) == 1


# --- no Run begins on a Child Task its Parent Task's merge will finish -----------------------


def a_run(task: dict, **fields) -> Run:
    return Run(
        task_id=task["id"],
        workflow_id="w",
        workflow_name="w",
        workflow={"steps": []},
        task_title=task["title"],
        **fields,
    )


def states_of(client: TestClient, task: dict) -> list[str]:
    return [r["state"] for r in client.get(f"/api/tasks/{task['id']}/runs").json()]


def test_no_run_begins_on_a_combined_child_while_the_parents_merge_works(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parent, [kid, reopened] = family(client, project, None, None)
    run_children(client, parent, claude, 2)
    later = make_task(client, project["id"], "added later", parent_id=parent["id"])
    write_workflow(workflows, "go", GATE.format(project=project["name"]))
    write_workflow(
        workflows,
        "on-label",
        f"version: 1\nname: on-label\nprojects: [{project['name']}]\n"
        "trigger: {label: build}\nsteps:\n"
        "  - {id: g, type: gate, message: Go, answers: [go]}\n",
    )
    cancelled = dispatched(client, kid["id"], "go")
    assert client.post(f"/api/runs/{cancelled['id']}/cancel").status_code == 200
    moved(client, reopened["id"], "done")
    before = states_of(client, kid), states_of(client, reopened)

    with working(client, parent["id"], Held(monkeypatch, github, "merge_open_pull_request")):
        response = dispatch(client, kid["id"], "go")
        refused(response)
        assert "Parent Task is being merged" in response.json()["message"]
        refused(retry_run(client, cancelled["id"]))
        refused(client.post(f"/api/tasks/{kid['id']}/merge/resolve"))
        label(client, kid["id"], "build")  # a Trigger
        with Session(client.app.state.engine) as db:  # whatever other path adds one
            db.add(a_run(kid))
            with pytest.raises(Exception, match="being merged"):
                db.commit()
        with Session(client.app.state.engine) as db:  # or brings one back, its state not read
            db.get(Run, cancelled["id"])
            db.expire_all()
            db.get(Run, cancelled["id"]).state = "queued"
            with pytest.raises(Exception, match="being merged"):
                db.commit()
        moved(client, reopened["id"], "later")  # which the merge finishes again
        refused(dispatch(client, reopened["id"], "go"))
        # The merge does not finish this one.
        assert dispatched(client, later["id"], "go")["state"] != "cancelled"

    assert columns(client, kid, reopened) == ["done", "done"]
    assert (states_of(client, kid), states_of(client, reopened)) == before
    assert states_of(client, later) == ["at_gate"]


def test_a_childs_run_unfinished_at_the_press_goes_on_while_the_merge_works(
    client: TestClient,
    project: dict,
    github: FakeGitHub,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parent, [kid] = family(client, project, None)
    run_children(client, parent, claude, 1)
    with Session(client.app.state.engine) as db:
        db.add(run := a_run(kid, state="running"))
        db.commit()
        run_id = run.id

    with working(client, parent["id"], Held(monkeypatch, github, "merge_open_pull_request")):
        with Session(client.app.state.engine) as db:
            db.get(Run, run_id).state = "at_gate"
            db.commit()
        assert get_run(client, run_id)["state"] == "at_gate"

    assert task_of(client, kid)["column"] == "done"
    assert get_run(client, run_id)["state"] == "cancelled"  # as before the merge took its time
