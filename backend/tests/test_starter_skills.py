"""Listing skills and switching Starter skills on and off, over HTTP.

The fake skill lister says what Claude Code lists.
"""

from pathlib import Path

import pytest
from fake_session_host import FakeSessionHost
from fake_skill_lister import FakeSkillLister
from fastapi.testclient import TestClient
from test_archiving import archive, unarchive
from test_projects import make_project

from cdeck.agents.skill_lister import Skill
from cdeck.config import Settings
from cdeck.main import create_app

REVIEW = Skill("review", "Review the diff.")
PR = Skill("tools:pr", "Write a PR body.")
DEPLOY = Skill("deploy", "Ship it.")


def read(skill: Skill) -> dict:
    return {"name": skill.name, "description": skill.description}


def starters(client: TestClient) -> list[tuple[int | None, str]]:
    response = client.get("/api/starter-skills")
    assert response.status_code == 200, response.text
    return [(s["project_id"], s["name"]) for s in response.json()]


def switch(client: TestClient, project_id: int | None, name: str, on: bool = True) -> None:
    body = {"project_id": project_id, "name": name, "on": on}
    response = client.put("/api/starter-skills", json=body)
    assert response.status_code == 204, response.text


@pytest.fixture
def alpha(
    client: TestClient, tmp_path: Path, session_host: FakeSessionHost, skill_lister: FakeSkillLister
) -> dict:
    """A Project whose directory has the skill `deploy`, beside the global `review`."""
    project = make_project(client, tmp_path, "alpha")
    skill_lister.global_skills = [REVIEW]
    skill_lister.project_skills[project["working_dir"]] = [DEPLOY]
    return project


def test_the_global_skills_are_those_listed_regardless_of_project(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister, alpha: dict
) -> None:
    skill_lister.global_skills = [REVIEW, PR]

    response = client.post("/api/skills")

    assert response.status_code == 200, response.text
    assert response.json() == [read(REVIEW), read(PR)]
    assert skill_lister.skill_listings == [None]


def test_a_projects_skills_are_those_listed_only_in_its_directory(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister, alpha: dict
) -> None:
    response = client.post(f"/api/projects/{alpha['id']}/skills")

    assert response.status_code == 200, response.text
    assert response.json() == [read(DEPLOY)]
    assert skill_lister.skill_listings == [None, alpha["working_dir"]]


def test_nothing_is_listed_until_asked_for(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister, alpha: dict
) -> None:
    switch(client, alpha["id"], "deploy")
    client.get("/api/projects")
    starters(client)

    assert skill_lister.skill_listings == []


def test_listing_one_project_lists_no_other(
    client: TestClient,
    session_host: FakeSessionHost,
    skill_lister: FakeSkillLister,
    alpha: dict,
    tmp_path: Path,
) -> None:
    (tmp_path / "beta").mkdir()
    make_project(client, tmp_path, "beta", working_dir=str(tmp_path / "beta"))

    client.post(f"/api/projects/{alpha['id']}/skills")

    assert skill_lister.skill_listings == [None, alpha["working_dir"]]


def test_skills_are_switched_on_and_off_globally_and_per_project(
    client: TestClient, alpha: dict
) -> None:
    switch(client, None, "review")
    switch(client, alpha["id"], "deploy")
    assert starters(client) == [(None, "review"), (alpha["id"], "deploy")]

    switch(client, None, "review", on=False)
    assert starters(client) == [(alpha["id"], "deploy")]

    switch(client, alpha["id"], "deploy", on=False)
    assert starters(client) == []


def test_switching_a_skill_to_what_it_is_changes_nothing(client: TestClient, alpha: dict) -> None:
    for project_id in (None, alpha["id"]):
        switch(client, project_id, "review", on=False)
        switch(client, project_id, "review")
        switch(client, project_id, "review")
    assert starters(client) == [(None, "review"), (alpha["id"], "review")]


def test_a_projects_toggle_is_its_own(client: TestClient, alpha: dict, tmp_path: Path) -> None:
    other = make_project(client, tmp_path, "beta")
    switch(client, alpha["id"], "deploy")
    switch(client, other["id"], "deploy")

    switch(client, other["id"], "deploy", on=False)

    assert starters(client) == [(alpha["id"], "deploy")]


def test_starter_skills_survive_a_restart(tmp_path: Path) -> None:
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'cdeck.db'}")
    with TestClient(create_app(settings, session_host=FakeSessionHost())) as first:
        switch(first, None, "review")

    with TestClient(create_app(settings, session_host=FakeSessionHost())) as second:
        assert starters(second) == [(None, "review")]


def test_switching_for_an_unknown_project_is_404(client: TestClient) -> None:
    body = {"project_id": 99, "name": "deploy", "on": True}

    response = client.put("/api/starter-skills", json=body)

    assert response.status_code == 404
    assert response.json()["reason"] == "project_not_found"
    assert starters(client) == []


@pytest.mark.parametrize(
    "body",
    [
        {"project_id": None, "name": "", "on": True},
        {"name": "review", "on": True},  # never global for want of a word
        {"project_id": None, "name": "review"},
    ],
)
def test_an_incomplete_switch_is_refused(client: TestClient, body: dict) -> None:
    assert client.put("/api/starter-skills", json=body).status_code == 422
    assert starters(client) == []


def test_listing_the_skills_of_an_unknown_project_is_404(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister
) -> None:
    response = client.post("/api/projects/99/skills")

    assert response.status_code == 404
    assert skill_lister.skill_listings == []


def test_a_skill_no_longer_listed_stays_switched_on_until_switched_off(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister, alpha: dict
) -> None:
    switch(client, None, "review")
    switch(client, alpha["id"], "deploy")
    skill_lister.global_skills = []
    skill_lister.project_skills.clear()

    assert client.post("/api/skills").json() == []
    assert client.post(f"/api/projects/{alpha['id']}/skills").json() == []
    assert starters(client) == [(None, "review"), (alpha["id"], "deploy")]

    switch(client, None, "review", on=False)
    switch(client, alpha["id"], "deploy", on=False)
    assert starters(client) == []


@pytest.mark.parametrize("listing", ["global", "project"])
def test_the_global_toggle_takes_over_once_a_listing_shows_a_skill_to_be_global(
    client: TestClient,
    session_host: FakeSessionHost,
    skill_lister: FakeSkillLister,
    alpha: dict,
    tmp_path: Path,
    listing: str,
) -> None:
    other = make_project(client, tmp_path, "beta")
    for project_id in (alpha["id"], other["id"]):
        switch(client, project_id, "deploy")
    switch(client, other["id"], "mine")
    archive(client, other["id"])
    skill_lister.global_skills = [REVIEW, DEPLOY]
    assert len(starters(client)) == 3  # nothing has shown cdeck yet

    path = "/api/skills" if listing == "global" else f"/api/projects/{alpha['id']}/skills"
    response = client.post(path)

    assert response.status_code == 200, response.text
    # Removed from every Project, and not switched on globally in their place.
    assert starters(client) == [(other["id"], "mine")]
    if listing == "project":
        assert response.json() == []


def test_the_global_toggle_of_a_skill_is_untouched_by_a_listing(
    client: TestClient, alpha: dict
) -> None:
    switch(client, None, "review")

    client.post("/api/skills")

    assert starters(client) == [(None, "review")]


def test_a_projects_skill_does_not_take_over_other_toggles(
    client: TestClient, alpha: dict, tmp_path: Path
) -> None:
    other = make_project(client, tmp_path, "beta")
    switch(client, None, "deploy")
    switch(client, other["id"], "deploy")

    client.post(f"/api/projects/{alpha['id']}/skills")

    assert starters(client) == [(None, "deploy"), (other["id"], "deploy")]


@pytest.mark.parametrize("failing", ["global", "project"])
def test_a_failed_listing_says_why_and_saved_toggles_stay(
    client: TestClient,
    session_host: FakeSessionHost,
    skill_lister: FakeSkillLister,
    alpha: dict,
    failing: str,
) -> None:
    switch(client, alpha["id"], "deploy")
    directory = None if failing == "global" else alpha["working_dir"]
    skill_lister.skill_listing_failures[directory] = "claude is not installed."

    response = client.post(f"/api/projects/{alpha['id']}/skills")

    assert response.status_code == 502
    assert response.json() == {"reason": "skills_unlisted", "message": "claude is not installed."}
    assert starters(client) == [(alpha["id"], "deploy")]
    switch(client, alpha["id"], "deploy", on=False)
    assert starters(client) == []


def test_a_failed_global_listing_says_why_and_removes_nothing(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister, alpha: dict
) -> None:
    switch(client, alpha["id"], "review")
    skill_lister.skill_listing_failures[None] = "no answer"

    response = client.post("/api/skills")

    assert response.status_code == 502
    assert response.json()["message"] == "no answer"
    assert starters(client) == [(alpha["id"], "review")]


def test_global_skills_take_over_even_if_the_projects_directory_cannot_be_listed(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister, alpha: dict
) -> None:
    switch(client, alpha["id"], "review")
    skill_lister.skill_listing_failures[alpha["working_dir"]] = "gone"

    assert client.post(f"/api/projects/{alpha['id']}/skills").status_code == 502
    assert starters(client) == []


def test_a_toggle_can_be_switched_while_skills_are_being_listed(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister, alpha: dict
) -> None:
    skill_lister.during_skill_listing = lambda: switch(client, alpha["id"], "review")

    client.post("/api/skills")

    assert starters(client) == []  # switched before the listing was answered, so taken over


def test_toggles_are_kept_when_a_project_is_archived_or_its_directory_changes(
    client: TestClient, alpha: dict, tmp_path: Path
) -> None:
    switch(client, alpha["id"], "deploy")

    archive(client, alpha["id"])
    assert starters(client) == [(alpha["id"], "deploy")]
    unarchive(client, alpha["id"])

    moved = tmp_path / "moved"
    moved.mkdir()
    response = client.patch(f"/api/projects/{alpha['id']}", json={"working_dir": str(moved)})
    assert response.status_code == 200, response.text
    assert client.post(f"/api/projects/{alpha['id']}/skills").json() == []
    assert starters(client) == [(alpha["id"], "deploy")]


def test_open_pages_are_told_when_a_listing_removes_toggles_and_only_then(
    client: TestClient, alpha: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    switch(client, alpha["id"], "review")
    published: list[None] = []
    monkeypatch.setattr(client.app.state.changes, "publish", lambda: published.append(None))

    client.post("/api/skills")
    assert len(published) == 1

    client.post("/api/skills")
    client.post(f"/api/projects/{alpha['id']}/skills")
    assert len(published) == 1


@pytest.mark.parametrize("listing", ["global", "project"])
@pytest.mark.parametrize("origin", ["https://evil.example", "null"])
def test_another_websites_listing_is_refused(
    client: TestClient,
    session_host: FakeSessionHost,
    skill_lister: FakeSkillLister,
    alpha: dict,
    listing: str,
    origin: str,
) -> None:
    switch(client, alpha["id"], "review")
    path = "/api/skills" if listing == "global" else f"/api/projects/{alpha['id']}/skills"

    response = client.post(path, headers={"origin": origin})

    assert response.status_code == 403
    assert response.json()["reason"] == "origin_not_allowed"
    assert skill_lister.skill_listings == []
    assert starters(client) == [(alpha["id"], "review")]


@pytest.mark.parametrize("listing", ["global", "project"])
def test_reading_lists_nothing(
    client: TestClient,
    session_host: FakeSessionHost,
    skill_lister: FakeSkillLister,
    alpha: dict,
    listing: str,
) -> None:
    # A GET is what another website can send without an Origin, which cdeck lets through.
    path = "/api/skills" if listing == "global" else f"/api/projects/{alpha['id']}/skills"

    assert client.get(path).status_code == 405
    assert skill_lister.skill_listings == []
