"""Intake as the Board lists it, and where each Card there says it came from (ADR-0082).

Its Projects are laid out unlike this repository and, but where a test says otherwise, have no
GitHub repo and no Workflow.
"""

from pathlib import Path

from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from sqlmodel import Session
from test_intake import AGENT, into_intake, read, set_parent
from test_projects import make_project
from test_sync import REPO, sync
from test_tasks import board, make_task

from cdeck.board.models import Task


def intake(client: TestClient, project: dict, **params) -> list[dict]:
    response = client.get(f"/api/projects/{project['id']}/board", params=params)
    assert response.status_code == 200, response.text
    return response.json()["intake"]


def agents_task(client: TestClient, project: dict, title: str, **body) -> dict:
    response = client.post(
        f"/api/projects/{project['id']}/tasks", json={"title": title, **body}, headers=AGENT
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_the_board_lists_the_cards_of_intake_apart_from_its_columns(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "ledger")
    assert intake(client, project) == []
    first = make_task(client, project["id"], "first")
    second = make_task(client, project["id"], "second")
    into_intake(client, first["id"])
    into_intake(client, second["id"])

    assert [t["title"] for t in intake(client, project)] == ["first", "second"]
    shown = board(client, project["id"])
    assert shown["next"] == shown["later"] == shown["done"] == []


def test_a_child_task_inside_a_parent_in_intake_has_no_card_but_is_read_with_the_children(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "ledger")
    parent = make_task(client, project["id"], "parent")
    child = make_task(client, project["id"], "child")
    set_parent(client, child["id"], parent["id"])
    into_intake(client, parent["id"])
    into_intake(client, child["id"])

    assert [t["title"] for t in intake(client, project)] == ["parent"]
    every = intake(client, project, with_children="true")
    assert [t["title"] for t in every] == ["parent", "child"]


def test_a_task_an_agent_made_says_so_and_your_own_has_no_source(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "ledger")
    mine = make_task(client, project["id"], "mine")
    theirs = agents_task(client, project, "theirs")

    assert read(client, mine["id"])["source"] is None
    assert theirs["source"] == "Made by an Agent"


def test_an_issues_task_says_its_number_and_who_filed_it(
    client: TestClient, github: FakeGitHub, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path, "ledger", github_repo=REPO)
    github.open_issue(REPO, 42, "Theirs", author="octocat")
    github.open_issue(REPO, 43, "Ghost", author=None)
    sync(client, project["id"])

    by_title = {t["title"]: t["source"] for t in board(client, project["id"])["intake"]}

    assert by_title == {"Theirs": "#42 by octocat", "Ghost": "#43"}


def test_a_task_whose_issue_is_gone_has_no_source(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path, "ledger")
    task = make_task(client, project["id"], "was linked")
    with Session(client.app.state.engine) as db:
        stored = db.get(Task, task["id"])
        assert stored is not None
        stored.issue_author = "octocat"  # left behind without an Issue number
        db.add(stored)
        db.commit()

    assert read(client, task["id"])["source"] is None
