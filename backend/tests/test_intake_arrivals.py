"""What arrives in Intake (ADR-0082): every Issue new to cdeck, every deferred finding and every
Task an Agent makes, and what the command says of them. The Projects here are not laid out like
this repository and have no Triage Workflow; those without Issues have no GitHub repo either.
"""

from pathlib import Path

import pytest
from cdeck_cli_runner import CdeckCli
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from helpers import moved
from intake_helpers import sync_and_take_on
from run_helpers import dispatched, finished
from sqlmodel import Session
from test_child_tasks import set_parent
from test_finding_tasks import GATE, deferred
from test_findings import gives, review
from test_gate_steps import answer
from test_link_copy import parent_number, pending, read, task_id
from test_repeat_steps import flow, returns
from test_sync import REPO, sync
from test_take_on import taken
from test_tasks import board, make_task
from workflow_helpers import write_workflow
from worktree_helpers import switched_on, updated

from cdeck.board.models import Task

AGENT = {"X-Cdeck-Author": "agent"}


def created(client: TestClient, project: dict, title: str = "t", **body) -> dict:
    """A Task an Agent makes."""
    response = client.post(
        f"/api/projects/{project['id']}/tasks", json={"title": title, **body}, headers=AGENT
    )
    assert response.status_code == 201, response.text
    return response.json()


def placed(task: dict) -> tuple[str, bool]:
    """A Task's Column and whether it is taken on."""
    return task["column"], task["taken_on_at"] is not None


def take_on(client: TestClient, number: int) -> None:
    taken(client, task_id(client, number), triage=False)


# --- Sync ----------------------------------------------------------------------------------


def test_every_new_issue_arrives_in_intake_whoever_filed_it(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 1, "Mine", author="me")
    github.open_issue(REPO, 2, "A stranger's", author="octocat")

    sync(client, project["id"])

    shown = board(client, project["id"])
    assert [t["issue_number"] for t in shown["intake"]] == [1, 2]
    assert [placed(t) for t in shown["intake"]] == [("intake", False)] * 2
    assert shown["later"] == shown["next"] == []


def test_a_sub_issue_of_a_task_on_the_board_keeps_it_and_waits_in_intake(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 1, "parent")
    sync_and_take_on(client, project["id"])
    github.open_issue(REPO, 2, "child")
    github.link_sub_issue(REPO, 1, 2)

    sync(client, project["id"])

    assert parent_number(client, 2) == 1
    assert placed(read(client, 2)) == ("intake", False)
    assert [t["issue_number"] for t in board(client, project["id"])["intake"]] == [2]

    take_on(client, 2)

    assert placed(read(client, 2)) == ("later", True)  # Open under its Parent Task
    assert [t["issue_number"] for t in board(client, project["id"])["later"]] == [1]


def test_a_parent_and_its_sub_issue_arriving_together_are_both_in_intake(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 1, "parent")
    github.open_issue(REPO, 2, "child")
    github.link_sub_issue(REPO, 1, 2)

    sync(client, project["id"])

    assert parent_number(client, 2) == 1
    assert placed(read(client, 2)) == ("intake", False)
    assert [t["issue_number"] for t in board(client, project["id"])["intake"]] == [1]


def test_a_parent_arriving_after_its_sub_issue_takes_it_in(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.link_sub_issue(REPO, 1, 2)
    github.open_issue(REPO, 2, "child")
    sync(client, project["id"])
    github.open_issue(REPO, 1, "parent")

    sync(client, project["id"])

    assert parent_number(client, 2) == 1
    assert pending(client) == []
    assert [t["issue_number"] for t in board(client, project["id"])["intake"]] == [1]


def test_a_parent_in_intake_is_copied_onto_a_taken_on_task_once_the_parent_is_taken_on(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.link_sub_issue(REPO, 1, 2)
    github.open_issue(REPO, 2, "child")
    sync_and_take_on(client, project["id"])
    github.open_issue(REPO, 1, "parent")

    for _ in range(2):  # it waits, however often Sync runs
        sync(client, project["id"])
        assert parent_number(client, 2) is None
        assert [(kind, number) for _, kind, number in pending(client)] == [("parent", 1)]
        assert [t["issue_number"] for t in board(client, project["id"])["later"]] == [2]

    take_on(client, 1)
    sync(client, project["id"])

    assert parent_number(client, 2) == 1
    assert pending(client) == []
    assert [t["issue_number"] for t in board(client, project["id"])["later"]] == [1]


def test_a_sub_issue_waiting_in_intake_does_not_keep_its_parent_from_closing(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 1, "parent")
    sync_and_take_on(client, project["id"])
    github.open_issue(REPO, 2, "child")
    github.link_sub_issue(REPO, 1, 2)
    sync(client, project["id"])

    github.close_issue(REPO, 1)
    sync(client, project["id"])

    assert read(client, 1)["column"] == "done"
    assert placed(read(client, 2)) == ("intake", False)


def test_the_link_of_a_taken_on_task_in_done_waits_for_its_parent_to_be_taken_on(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.link_sub_issue(REPO, 1, 2)
    github.open_issue(REPO, 2, "child")
    sync_and_take_on(client, project["id"])
    moved(client, task_id(client, 2), "done")
    github.open_issue(REPO, 1, "parent")

    sync(client, project["id"])

    assert parent_number(client, 2) is None
    assert [(kind, number) for _, kind, number in pending(client)] == [("parent", 1)]
    take_on(client, 1)
    sync(client, project["id"])
    assert parent_number(client, 2) == 1


def test_a_waiting_parent_link_is_dropped_once_you_set_the_parent_yourself(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.link_sub_issue(REPO, 1, 2)
    github.open_issue(REPO, 2, "child")
    sync_and_take_on(client, project["id"])
    github.open_issue(REPO, 1, "parent")
    sync(client, project["id"])
    mine = make_task(client, project["id"], "mine")
    set_parent(client, task_id(client, 2), mine["id"])

    take_on(client, 1)
    sync(client, project["id"])

    assert read(client, 2)["parent_id"] == mine["id"]
    assert pending(client) == []


def test_a_reopened_issue_goes_to_later_if_its_task_was_taken_on_and_else_to_intake(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 1, "taken on")
    sync_and_take_on(client, project["id"])
    github.open_issue(REPO, 2, "never taken on")
    sync(client, project["id"])
    for number in (1, 2):
        github.close_issue(REPO, number)
    sync(client, project["id"])
    assert [placed(read(client, n)) for n in (1, 2)] == [("done", True), ("done", False)]

    for number in (1, 2):
        github.reopen_issue(REPO, number)
    sync(client, project["id"])

    assert [placed(read(client, n)) for n in (1, 2)] == [("later", True), ("intake", False)]


def turned_down(client: TestClient, number: int) -> None:
    response = client.post(
        f"/api/tasks/{task_id(client, number)}/turn-down", json={"children": "wontfix"}
    )
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("child_reopens_too", [False, True], ids=["before", "in-the-same-sync"])
def test_a_reopened_issue_never_taken_on_goes_to_later_over_an_open_taken_on_task(
    client: TestClient, github: FakeGitHub, project: dict, child_reopens_too: bool
) -> None:
    for number in (1, 2, 3):
        github.open_issue(REPO, number, f"level {number}")
    github.link_sub_issue(REPO, 1, 2)
    github.link_sub_issue(REPO, 2, 3)
    sync(client, project["id"])
    turned_down(client, 1)
    moved(client, task_id(client, 3), "later")
    if child_reopens_too:
        moved(client, task_id(client, 3), "done")
        github.close_issue(REPO, 3)
    github.close_issue(REPO, 1)
    sync(client, project["id"])

    github.reopen_issue(REPO, 1)
    if child_reopens_too:
        github.reopen_issue(REPO, 3)
    sync(client, project["id"])

    assert placed(read(client, 1)) == ("later", True)
    assert placed(read(client, 3)) == ("later", True)
    assert board(client, project["id"])["intake"] == []


def test_a_reopened_issue_never_taken_on_goes_to_later_over_a_taken_on_task_in_done(
    client: TestClient, github: FakeGitHub, project: dict
) -> None:
    for number in (1, 2):
        github.open_issue(REPO, number, f"level {number}")
    github.link_sub_issue(REPO, 1, 2)
    sync(client, project["id"])
    turned_down(client, 1)
    moved(client, task_id(client, 2), "later")
    moved(client, task_id(client, 2), "done")
    github.close_issue(REPO, 1)
    sync(client, project["id"])

    github.reopen_issue(REPO, 1)
    sync(client, project["id"])

    assert placed(read(client, 1)) == ("later", True)
    assert placed(read(client, 2)) == ("done", True)


def test_a_merged_pull_request_moves_a_task_in_intake_to_done(
    client: TestClient, github: FakeGitHub, git: FakeGit, tmp_path: Path
) -> None:
    project = updated(client, switched_on(client, git, tmp_path)["id"], github_repo=REPO)
    github.open_issue(REPO, 1, "one")
    sync(client, project["id"])
    # No branch is made for a Task in Intake, so give it one as a Task could have kept it.
    with Session(client.app.state.engine) as db:
        task = db.get(Task, task_id(client, 1))
        assert task is not None
        task.worktree_branch = "work"
        db.add(task)
        db.commit()
    github.merge_pull_request(REPO, "work", 9)

    sync(client, project["id"])

    assert placed(read(client, 1)) == ("done", False)


def test_a_merged_pull_request_finishes_a_parent_whose_only_open_child_is_in_intake(
    client: TestClient, github: FakeGitHub, git: FakeGit, tmp_path: Path
) -> None:
    project = updated(client, switched_on(client, git, tmp_path)["id"], github_repo=REPO)
    top = make_task(client, project["id"], "parent")
    github.open_issue(REPO, 1, "child")
    sync(client, project["id"])
    set_parent(client, task_id(client, 1), top["id"])
    with Session(client.app.state.engine) as db:
        task = db.get(Task, top["id"])
        assert task is not None
        task.worktree_branch = "work"
        db.add(task)
        db.commit()
    github.merge_pull_request(REPO, "work", 9)

    sync(client, project["id"])

    assert board(client, project["id"])["done"][0]["id"] == top["id"]
    assert placed(read(client, 1)) == ("intake", False)


# --- An Agent's Tasks ----------------------------------------------------------------------


def test_an_agents_task_lands_in_intake_whatever_column_it_asks_for(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    project = switched_on(client, git, tmp_path)
    first = make_task(client, project["id"], "first")

    asked = [
        created(client, project),
        created(client, project, column="later"),
        created(client, project, column="next", blocked_by=[first["id"]]),
    ]

    assert [placed(t) for t in asked] == [("intake", False)] * 3
    assert [b["id"] for b in asked[2]["blocked_by"]] == [first["id"]]


def test_an_agents_child_task_of_a_taken_on_task_is_taken_on(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    project = switched_on(client, git, tmp_path)
    parent = make_task(client, project["id"], "parent")

    child = created(client, project, parent_id=parent["id"])

    assert placed(child) == ("later", True)
    assert child["parent_id"] == parent["id"]


# --- Every way of making a Task -------------------------------------------------------------


def test_every_way_of_making_a_task_puts_it_in_its_column(
    client: TestClient,
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    cdeck_cli: CdeckCli,
) -> None:
    project = updated(client, switched_on(client, git, tmp_path)["id"], github_repo=REPO)
    plus = make_task(client, project["id"], "+", column="next")
    idea = client.post("/api/ideas", json={"text": "idea", "project_id": project["id"]}).json()
    promoted = client.post(f"/api/ideas/{idea['id']}/promote", json={"tasks": [{"title": "p"}]})
    assert promoted.status_code == 200, promoted.text
    session = client.post(f"/api/projects/{project['id']}/new-session", json={})
    assert session.status_code == 201, session.text
    api_child = created(client, project, "child", parent_id=plus["id"])
    agents = created(client, project, "agent")
    in_intake_child = created(client, project, "under agent", parent_id=agents["id"])
    commanded = cdeck_cli("create", "commanded", "--project", project["name"])
    assert commanded.code == 0, commanded.err
    github.open_issue(REPO, 5, "issue")
    sync(client, project["id"])
    plan = {"id": "plan", "type": "task", "create": {"from": "review.findings"}}
    write_workflow(
        workflows,
        "flow",
        flow([review("review"), GATE, plan], project=project["name"]),
    )
    origin = make_task(client, project["id"], "origin")
    returns(claude, gives(deferred(title="found"), verdict="clean"))
    run = finished(client, dispatched(client, origin["id"], "flow")["id"], timeout=60)
    assert run["state"] == "at_gate", run
    assert answer(client, run["id"], "go").status_code == 200
    run = finished(client, run["id"], timeout=60)
    assert run["state"] == "completed", run

    found = client.get(f"/api/projects/{project['id']}/tasks").json()
    by_title = {t["title"]: placed(t) for t in found}

    opened = session.json()["title"]  # New session
    assert by_title.pop(opened) == ("now", True)
    assert by_title == {
        "+": ("next", True),
        "p": ("later", True),
        "origin": ("later", True),
        "child": ("later", True),  # an Agent's, under a taken-on Task
        "agent": ("intake", False),
        "under agent": ("intake", False),
        "commanded": ("intake", False),
        "issue": ("intake", False),
        "found": ("intake", False),  # a deferred finding
    }
    assert (api_child["column"], in_intake_child["column"]) == ("later", "intake")


# --- What is Blocked ------------------------------------------------------------------------


def test_blocked_total_leaves_out_tasks_in_intake_and_a_blocker_there_still_blocks(
    client: TestClient, tmp_path: Path, git: FakeGit
) -> None:
    project = switched_on(client, git, tmp_path)
    mine = make_task(client, project["id"], "mine")
    waiting = created(client, project, "waiting", blocked_by=[mine["id"]])
    created(client, project, "below", parent_id=waiting["id"], blocked_by=[mine["id"]])
    assert board(client, project["id"])["blocked_total"] == 0

    other = make_task(client, project["id"], "other")
    client.post(f"/api/tasks/{other['id']}/blockers", json={"blocker_id": waiting["id"]})
    assert board(client, project["id"])["blocked_total"] == 1
    [blocker] = client.get(f"/api/tasks/{other['id']}").json()["blocked_by"]
    assert blocker["in_intake"] is True
    [free] = client.get(f"/api/tasks/{waiting['id']}").json()["blocked_by"]
    assert free["in_intake"] is False


# --- The command ----------------------------------------------------------------------------


def test_create_says_that_the_task_is_in_intake(
    client: TestClient, tmp_path: Path, git: FakeGit, cdeck_cli: CdeckCli
) -> None:
    project = switched_on(client, git, tmp_path)
    cwd = project["working_dir"]
    parent = make_task(client, project["id"], "parent")

    made = cdeck_cli("create", "new", cwd=cwd)
    child = cdeck_cli("create", "under", "--parent", f"T-{parent['number']}", cwd=cwd)

    name = made.out.strip()
    assert name.startswith("T-") and "\n" not in name
    assert made.err == f"{name} is in Intake until the person takes it on in cdeck.\n"
    assert child.err == ""


def test_show_and_list_name_intake_and_ready_leaves_it_out(
    client: TestClient, tmp_path: Path, git: FakeGit, cdeck_cli: CdeckCli
) -> None:
    project = switched_on(client, git, tmp_path)
    cwd = project["working_dir"]
    mine = make_task(client, project["id"], "mine")
    agents = created(client, project, "agents")
    created(client, project, "inside", parent_id=agents["id"])

    shown = cdeck_cli("show", f"T-{agents['number']}", cwd=cwd)
    listed = cdeck_cli("list", cwd=cwd)
    in_intake = cdeck_cli("list", "--column", "intake", cwd=cwd)
    ready = cdeck_cli("list", "--ready", cwd=cwd)
    frontier = cdeck_cli("list", "--parent", f"T-{agents['number']}", "--ready", cwd=cwd)

    assert "Column: intake" in shown.out
    assert [line.split("  ")[1] for line in listed.out.splitlines()] == [
        "later",
        "intake",
        "intake",
    ]
    assert [line.split("  ")[-1] for line in in_intake.out.splitlines()] == ["agents", "inside"]
    assert [line.split("  ")[0] for line in ready.out.splitlines()] == [f"T-{mine['number']}"]
    assert frontier.out == "No Tasks.\n"

    moved(client, mine["id"], "done")
    taken(client, agents["id"], triage=False)
    frontier = cdeck_cli("list", "--parent", f"T-{agents['number']}", "--ready", cwd=cwd)
    assert [line.split("  ")[-1] for line in frontier.out.splitlines()] == ["inside"]
