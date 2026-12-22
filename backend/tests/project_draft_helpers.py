"""A Project laid out nothing like cdeck's repository, with Kinds, Areas and Tracks of its own,
and submitting a Draft of them as an Agent working there.
"""

from pathlib import Path

from fastapi.testclient import TestClient
from test_projects import make_project
from test_tasks import make_task
from track_helpers import project_of, rule
from workflow_helpers import minimal

AGENT = {"X-Cdeck-Author": "agent"}

HUMAN_RULE = rule("human", "human", kinds=["human"])
CATCH_ALL = rule("default", "human")
RESEARCH = rule("research", "dig", kinds=["research"])
INDEXING = rule("indexing", "human", areas=["index"])
TRACKS = [HUMAN_RULE, RESEARCH, INDEXING, CATCH_ALL]


def kind(name: str, description: str = "Covers it.") -> dict:
    return {"name": name, "description": description}


def names(entries: list[dict]) -> list[str]:
    return [entry["name"] for entry in entries]


def make_almanac(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    """The Project `almanac`, a book: Kinds `research` and `copyedit`, Areas `chapters` and
    `index`, and a Track for each of research (the Workflow `dig`) and the index.
    """
    directory = tmp_path / "almanac"
    (directory / "manuscript").mkdir(parents=True)
    project = make_project(client, directory, "almanac")
    minimal(workflows, "dig", "almanac")
    response = client.patch(
        f"/api/projects/{project['id']}",
        json={
            "kinds": [*project["kinds"], kind("research"), kind("copyedit")],
            "areas": [kind("chapters"), kind("index")],
            "tracks": TRACKS,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def agent_on(client: TestClient, project: dict) -> tuple[dict[str, str], int]:
    """The headers of an Agent working on a new Task of the Project, and the Task's number."""
    task = make_task(client, project["id"], "Sort out the rules")
    return {**AGENT, "X-Cdeck-Session": str(task["id"])}, task["id"]


def submit(client: TestClient, project: dict, headers: dict | None = None, **body):
    """Submit a Draft, by default as a new Agent of the Project."""
    if headers is None:
        headers, _ = agent_on(client, project)
    return client.post(
        "/api/project-drafts",
        json={"project_id": project["id"], "reason": "Because.", **body},
        headers=headers,
    )


def submitted(client: TestClient, project: dict, headers: dict | None = None, **body) -> dict:
    response = submit(client, project, headers, **body)
    assert response.status_code == 201, response.text
    return response.json()


def summary_of(client: TestClient, project: dict) -> dict:
    response = client.get(f"/api/project-drafts/{project['id']}/summary")
    assert response.status_code == 200, response.text
    return response.json()


def current(client: TestClient, project: dict) -> dict:
    return project_of(client, project["id"])
