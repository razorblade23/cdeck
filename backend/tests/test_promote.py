from pathlib import Path

from fastapi.testclient import TestClient
from test_ideas import capture, inbox
from test_projects import make_project
from test_tasks import board, make_task, titles


def promote(client: TestClient, idea_id: int, tasks: list[dict], **extra):
    return client.post(f"/api/ideas/{idea_id}/promote", json={"tasks": tasks, **extra})


def test_promoting_to_one_task_uses_the_ideas_project_and_lands_in_later(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "do it", project_id=project["id"])

    response = promote(client, idea["id"], [{"title": "Do it", "body": "do it"}])

    assert response.status_code == 200, response.text
    [task] = response.json()["tasks"]
    assert task["project_id"] == project["id"]
    assert task["column"] == "later"
    assert task["body"] == "do it"
    assert response.json()["idea"]["state"] == "promoted"
    assert titles(board(client, project["id"])["later"]) == ["Do it"]


def test_promoting_leaves_the_inbox(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "x", project_id=project["id"])
    other = capture(client, "y")

    promote(client, idea["id"], [{"title": "x"}])

    assert [i["id"] for i in inbox(client)] == [other["id"]]
    assert board(client, project["id"])["open_idea_count"] == 0


def test_promoting_to_several_tasks_in_chosen_columns(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    make_task(client, pid, "existing", column="next")
    idea = capture(client, "big", project_id=pid)

    response = promote(
        client,
        idea["id"],
        [
            {"title": "one", "column": "next"},
            {"title": "two"},
            {"title": "three", "column": "next"},
        ],
    )

    assert response.status_code == 200
    assert titles(response.json()["tasks"]) == ["one", "two", "three"]
    state = board(client, pid)
    assert titles(state["next"]) == ["existing", "one", "three"]
    assert titles(state["later"]) == ["two"]


def test_a_task_can_be_promoted_to_a_given_position(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    make_task(client, pid, "a", column="next")
    make_task(client, pid, "b", column="next")
    idea = capture(client, "x", project_id=pid)

    promote(client, idea["id"], [{"title": "top", "column": "next", "position": 0}])

    assert titles(board(client, pid)["next"]) == ["top", "a", "b"]


def test_target_project_overrides_the_ideas_project(client: TestClient, tmp_path: Path) -> None:
    a = make_project(client, tmp_path, name="a")["id"]
    b = make_project(client, tmp_path, name="b")["id"]
    idea = capture(client, "x", project_id=a)

    response = promote(client, idea["id"], [{"title": "x"}], project_id=b)

    assert response.status_code == 200
    assert titles(board(client, b)["later"]) == ["x"]
    assert board(client, a)["later"] == []


def test_an_idea_without_a_project_needs_a_target_project(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "loose")

    refused = promote(client, idea["id"], [{"title": "x"}])
    assert refused.status_code == 422
    assert inbox(client)[0]["id"] == idea["id"]

    ok = promote(client, idea["id"], [{"title": "x"}], project_id=project["id"])
    assert ok.status_code == 200
    assert titles(board(client, project["id"])["later"]) == ["x"]


def test_an_empty_task_list_or_blank_title_is_refused(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "x", project_id=project["id"])

    assert promote(client, idea["id"], []).status_code == 422
    assert promote(client, idea["id"], [{"title": " "}]).status_code == 422
    assert inbox(client)[0]["state"] == "open"


def test_promoting_an_unknown_idea_or_project_is_404(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "x", project_id=project["id"])

    assert promote(client, 999, [{"title": "x"}]).status_code == 404
    assert promote(client, idea["id"], [{"title": "x"}], project_id=999).status_code == 404


def test_promotion_that_overfills_now_is_refused_as_a_whole(
    client: TestClient, tmp_path: Path
) -> None:
    pid = make_project(client, tmp_path)["id"]
    make_task(client, pid, "held", column="now")
    idea = capture(client, "x", project_id=pid)

    response = promote(
        client,
        idea["id"],
        [
            {"title": "later one"},
            {"title": "n1", "column": "now"},
            {"title": "n2", "column": "now"},
        ],
    )

    assert response.status_code == 409
    assert response.json()["reason"] == "wip_limit_reached"
    state = board(client, pid)
    assert titles(state["now"]) == ["held"]
    assert state["later"] == []
    assert inbox(client)[0]["id"] == idea["id"]
    assert inbox(client)[0]["state"] == "open"


def test_promotion_counts_now_across_projects(client: TestClient, tmp_path: Path) -> None:
    a = make_project(client, tmp_path, name="a")["id"]
    b = make_project(client, tmp_path, name="b")["id"]
    make_task(client, a, "x", column="now")
    make_task(client, a, "y", column="now")
    idea = capture(client, "z", project_id=b)

    response = promote(client, idea["id"], [{"title": "z", "column": "now"}])

    assert response.status_code == 409


def test_promoting_into_an_archived_project_is_refused(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    idea = capture(client, "x", project_id=project["id"])
    client.post(f"/api/projects/{project['id']}/archive")

    response = promote(client, idea["id"], [{"title": "x"}])

    assert response.status_code == 409
    assert response.json()["reason"] == "project_archived"
    assert inbox(client)[0]["id"] == idea["id"]


def test_only_open_ideas_can_be_promoted(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    promoted = capture(client, "p", project_id=pid)
    dropped = capture(client, "d", project_id=pid)
    promote(client, promoted["id"], [{"title": "p"}])
    client.post(f"/api/ideas/{dropped['id']}/drop")

    again = promote(client, promoted["id"], [{"title": "again"}])
    after_drop = promote(client, dropped["id"], [{"title": "no"}])

    assert again.status_code == 409
    assert again.json()["reason"] == "idea_not_open"
    assert after_drop.status_code == 409
    assert titles(board(client, pid)["later"]) == ["p"]
    assert client.post(f"/api/ideas/{promoted['id']}/drop").status_code == 409


def test_promoted_tasks_link_back_to_their_idea(client: TestClient, tmp_path: Path) -> None:
    pid = make_project(client, tmp_path)["id"]
    idea = capture(client, "x", project_id=pid)

    [task] = promote(client, idea["id"], [{"title": "x"}]).json()["tasks"]

    assert task["source_idea_id"] == idea["id"]
    assert client.get(f"/api/tasks/{task['id']}").json()["source_idea_id"] == idea["id"]


def test_inbox_shows_archived_project_for_ideas_tied_to_one(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    capture(client, "x", project_id=project["id"])
    client.post(f"/api/projects/{project['id']}/archive")

    assert inbox(client)[0]["project_archived"] is True
