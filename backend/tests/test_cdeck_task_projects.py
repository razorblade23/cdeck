"""`cdeck task` with two Projects: which one a command is about, and whose Labels it shows."""

from pathlib import Path

import pytest
from cdeck_cli_runner import CdeckCli
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from intake_helpers import sync_and_take_on
from test_link_copy import task_id
from test_projects import make_project
from test_sync import REPO
from test_tasks import board, make_task
from tmux_server import project_dir
from worktree_helpers import with_worktree


@pytest.fixture
def other(client: TestClient, project: dict, tmp_path: Path) -> dict:
    """A Project listed before `project`, as its name sorts first."""
    return make_project(
        client, project_dir(tmp_path, "aaa-other"), "aaa-other", github_repo="o/other"
    )


@pytest.mark.parallel_sessions
def test_a_command_in_a_worktree_is_about_the_project_of_that_task(
    cdeck_cli: CdeckCli,
    client: TestClient,
    session_host: FakeSessionHost,
    project: dict,
    other: dict,
) -> None:
    task, worktree = with_worktree(client, session_host, project, "in a worktree")
    moved(client, task["id"], "now")  # the Now strip spans every Project

    result = cdeck_cli("create", "from the worktree", "--json", cwd=worktree)

    name = f"T-{result.json()['number']}"
    assert (result.code, result.err) == (
        0,
        f"{name} is in Intake until the person takes it on in cdeck.\n",
    )
    assert result.json()["project_id"] == project["id"]


def test_an_issue_number_is_the_task_of_this_project_not_one_in_now_of_another(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict, other: dict
) -> None:
    github.open_issue(REPO, 42, "mine")
    github.open_issue("o/other", 42, "theirs")
    sync_and_take_on(client, project["id"])
    sync_and_take_on(client, other["id"])
    theirs = board(client, other["id"])["later"][0]["id"]
    moved(client, theirs, "now")

    result = cdeck_cli("show", "#42", "--json", cwd=project["working_dir"])

    assert (result.code, result.err) == (0, "")
    assert result.json()["project_id"] == project["id"]


def test_list_has_the_tasks_in_now_of_this_project_only(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, other: dict
) -> None:
    mine = make_task(client, project["id"], "mine")
    theirs = make_task(client, other["id"], "theirs")
    moved(client, mine["id"], "now")
    moved(client, theirs["id"], "now")

    result = cdeck_cli("list", cwd=other["working_dir"])
    here = cdeck_cli("list", "--column", "now", cwd=project["working_dir"])

    assert [line.split("  ")[3] for line in result.out.splitlines()] == ["theirs"]
    assert [line.split("  ")[3] for line in here.out.splitlines()] == ["mine"]


# Labels


def test_only_cdecks_labels_are_shown_not_those_the_issue_had(
    cdeck_cli: CdeckCli, client: TestClient, github: FakeGitHub, project: dict
) -> None:
    github.open_issue(REPO, 7, "x", labels=("needs-triage",))
    sync_and_take_on(client, project["id"])
    number = task_id(client, 7)
    client.post(f"/api/tasks/{number}/labels", json={"name": "ready-for-agent"})
    client.delete(f"/api/tasks/{number}/labels/needs-triage")
    cwd = project["working_dir"]

    listed = cdeck_cli("list", "--label", "needs-triage", cwd=cwd)
    shown = cdeck_cli("show", f"T-{number}")
    exported = cdeck_cli("export", "--all", "--to", str(Path(cwd) / "out"), cwd=cwd)

    assert listed.out == "No Tasks.\n"
    assert "Labels: ready-for-agent\n" in shown.out
    assert exported.code == 0, exported.err
    [written] = (Path(cwd) / "out").glob(f"T-{number}-*.md")
    assert "needs-triage" not in written.read_text()


def test_list_matches_a_label_without_regard_to_case(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    task = make_task(client, project["id"], "t")
    client.post(f"/api/tasks/{task['id']}/labels", json={"name": "Bug"})

    result = cdeck_cli("list", "--label", "bug", cwd=project["working_dir"])

    assert result.out.startswith(f"T-{task['id']}")
