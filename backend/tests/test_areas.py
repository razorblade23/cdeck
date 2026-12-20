"""Areas (ADR-0061): a Project's own ordered list, saved whole through the Project API."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_projects import make_project

from cdeck.board import areas

AGENT = {"X-Cdeck-Author": "agent"}


def save(client: TestClient, project_id: int, value: list[dict], **kw):
    return client.patch(f"/api/projects/{project_id}", json={"areas": value}, **kw)


def area(name: str, description: str = "Covers it.") -> dict:
    return {"name": name, "description": description}


def test_a_project_has_no_areas_at_first(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    assert project["areas"] == []


def test_areas_are_saved_whole_in_the_given_order(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    response = save(client, project["id"], [area("finance"), area("auth", "Sign-in  and\nroles")])

    assert response.status_code == 200
    expected = [area("finance"), area("auth", "Sign-in and roles")]
    assert response.json()["areas"] == expected
    assert client.get("/api/projects").json()[0]["areas"] == expected
    assert save(client, project["id"], [area("auth")]).json()["areas"] == [
        area("auth", "Covers it.")
    ]
    assert save(client, project["id"], []).json()["areas"] == []


def test_saving_other_settings_leaves_the_areas(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)
    save(client, project["id"], [area("finance")])

    renamed = client.patch(f"/api/projects/{project['id']}", json={"name": "beta"}).json()

    assert renamed["areas"] == [area("finance")]


def test_areas_of_one_project_are_not_in_another(client: TestClient, tmp_path: Path) -> None:
    mine = make_project(client, tmp_path, "mine")
    other = make_project(client, tmp_path, "other")

    save(client, mine["id"], [area("finance")])

    by_name = {p["name"]: p["areas"] for p in client.get("/api/projects").json()}
    assert by_name == {"mine": [area("finance")], "other": []}
    assert save(client, other["id"], [area("finance")]).status_code == 200


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ([area("Two words")], "area_name_invalid"),
        ([area("1st")], "area_name_invalid"),
        ([area("a" * 25)], "area_name_invalid"),
        ([area("triage")], "area_name_invalid"),
        ([area("untriaged")], "area_name_invalid"),
        ([area("")], "area_name_invalid"),
        ([area("finance"), area("Finance")], "area_name_taken"),
        ([area("finance", "  ")], "area_description_empty"),
        ([area("finance", "x" * 301)], "area_description_too_long"),
    ],
)
def test_an_invalid_list_is_refused_with_the_reason(
    client: TestClient, tmp_path: Path, value: list[dict], reason: str
) -> None:
    project = make_project(client, tmp_path)
    save(client, project["id"], [area("kept")])

    response = save(client, project["id"], value)

    assert (response.status_code, response.json()["reason"]) == (422, reason)
    assert client.get("/api/projects").json()[0]["areas"] == [area("kept")]


def test_the_longest_name_and_description_are_accepted(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    response = save(client, project["id"], [area("a" * 24, "x" * 300)])

    assert response.status_code == 200


def test_an_agent_may_not_save_areas(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    response = save(client, project["id"], [area("finance")], headers=AGENT)

    assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")
    assert client.get("/api/projects").json()[0]["areas"] == []


def test_a_refusal_about_one_area_says_its_place_in_the_list(
    client: TestClient, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)

    refused = save(client, project["id"], [area("finance"), area("auth", " ")])

    body = refused.json()
    assert (body["reason"], body["field"], body["place"]) == ("area_description_empty", "areas", 1)


def test_dropping_an_area_in_use_is_refused_naming_three_users(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = make_project(client, tmp_path)
    save(client, project["id"], [area("finance"), area("auth")])
    users = {"finance": ["T-1", "T-2", "T-3", "T-4"], "auth": []}
    monkeypatch.setattr(areas, "users_of", lambda session, part, name, project: users[name])

    refused = save(client, project["id"], [area("auth")])
    reordered = save(client, project["id"], [area("auth"), area("finance")])
    dropped_unused = save(client, project["id"], [area("finance")])

    assert (refused.status_code, refused.json()["reason"]) == (409, "area_in_use")
    assert "T-1, T-2, T-3 and 1 more" in refused.json()["message"]
    assert reordered.status_code == 200
    assert dropped_unused.status_code == 200
