"""Starter skills are kept per Agent (ADR-0030): listing Codex's skills, switching them on and
starting a Session with one. The fake skill lister says what each Agent lists.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_launcher import FakeLauncher
from fake_session_host import FakeSessionHost
from fake_skill_lister import FakeSkillLister
from fastapi.testclient import TestClient
from test_projects import make_project
from test_start import start, started
from test_tasks import make_task

from cdeck.agents.codex.launching import CodexLauncher
from cdeck.agents.registry import CLAUDE_CODE, CODEX, claude_code_agent, codex_agent
from cdeck.agents.skill_lister import Skill
from cdeck.config import Settings
from cdeck.main import create_app

REVIEW = Skill("review", "Review the diff.")
TDD = Skill("mattpocock-skills:tdd", "Test first.")


@pytest.fixture
def codex_lister() -> FakeSkillLister:
    return FakeSkillLister()


@pytest.fixture
def client(
    tmp_path: Path,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    skill_lister: FakeSkillLister,
    codex_lister: FakeSkillLister,
) -> Iterator[TestClient]:
    settings = Settings(database_url="sqlite://", frontend_dist=tmp_path / "no-dist")
    agents = {
        CLAUDE_CODE: claude_code_agent(
            settings, installed=True, launcher=FakeLauncher(), skill_lister=skill_lister
        ),
        CODEX: codex_agent(settings, installed=True, skill_lister=codex_lister),
    }
    app = create_app(settings, github=github, session_host=session_host, agents=agents)
    with TestClient(app) as client:
        yield client


def switch(client: TestClient, project_id: int | None, name: str, agent: str, on: bool = True):
    body = {"project_id": project_id, "name": name, "on": on, "agent": agent}
    response = client.put("/api/starter-skills", json=body)
    assert response.status_code == 204, response.text


def saved(client: TestClient) -> list[tuple[str, int | None, str]]:
    found = client.get("/api/starter-skills").json()
    return sorted(((s["agent"], s["project_id"], s["name"]) for s in found), key=str)


def test_each_agent_lists_its_own_skills(
    client: TestClient, skill_lister: FakeSkillLister, codex_lister: FakeSkillLister
) -> None:
    skill_lister.global_skills = [REVIEW]
    codex_lister.global_skills = [TDD]

    codex = client.post("/api/skills", params={"agent": CODEX})
    claude = client.post("/api/skills")

    assert codex.json() == [{"name": TDD.name, "description": TDD.description}]
    assert claude.json() == [{"name": "review", "description": REVIEW.description}]
    assert codex_lister.skill_listings == [None]


def test_a_projects_codex_skills_are_those_listed_only_in_its_directory(
    client: TestClient, tmp_path: Path, codex_lister: FakeSkillLister
) -> None:
    project = make_project(client, tmp_path)
    codex_lister.global_skills = [TDD]
    codex_lister.project_skills[project["working_dir"]] = [REVIEW]

    response = client.post(f"/api/projects/{project['id']}/skills", params={"agent": CODEX})

    assert [s["name"] for s in response.json()] == ["review"]


def test_an_unknown_agent_cannot_list(client: TestClient) -> None:
    response = client.post("/api/skills", params={"agent": "nope"})

    assert response.status_code == 422
    assert response.json()["reason"] == "unknown_agent"


def test_starter_skills_are_switched_per_agent(client: TestClient, tmp_path: Path) -> None:
    project = make_project(client, tmp_path)

    switch(client, None, "review", CLAUDE_CODE)
    switch(client, None, "review", CODEX)
    switch(client, project["id"], "review", CODEX)
    switch(client, None, "review", CLAUDE_CODE, on=False)

    assert set(saved(client)) == {(CODEX, None, "review"), (CODEX, project["id"], "review")}


def test_a_switch_without_an_agent_is_for_claude_code(client: TestClient) -> None:
    response = client.put("/api/starter-skills", json={"project_id": None, "name": "x", "on": True})

    assert response.status_code == 204
    assert saved(client) == [(CLAUDE_CODE, None, "x")]


def test_a_global_listing_takes_over_only_the_projects_skills_of_its_own_agent(
    client: TestClient, tmp_path: Path, codex_lister: FakeSkillLister
) -> None:
    project = make_project(client, tmp_path)
    switch(client, project["id"], "review", CLAUDE_CODE)
    switch(client, project["id"], "review", CODEX)
    codex_lister.global_skills = [REVIEW]

    client.post("/api/skills", params={"agent": CODEX})

    assert saved(client) == [(CLAUDE_CODE, project["id"], "review")]


def test_start_with_a_codex_starter_skill_sends_dollar_name_then_the_prompt(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    switch(client, None, TDD.name, CODEX)
    task = make_task(client, project["id"], "Mine", body="Do it.")

    started(client, task["id"], agent=CODEX, starter_skill=TDD.name)

    prompt = session_host.launches[-1].conversation.prompt
    assert prompt == f"${TDD.name} Task T-1: Mine\n\nDo it."
    assert CodexLauncher().skill_invocation(TDD.name) == f"${TDD.name} "


def test_a_skill_that_is_a_starter_skill_of_another_agent_is_not_offered(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    switch(client, None, "review", CLAUDE_CODE)
    task = make_task(client, project["id"], "Mine")

    response = start(client, task["id"], agent=CODEX, starter_skill="review")

    assert response.status_code == 409
    assert response.json()["reason"] == "not_starter_skill"
    assert session_host.launches == []
