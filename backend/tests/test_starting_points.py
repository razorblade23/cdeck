"""The Starting points cdeck ships, listed over the web API (ADR-0060)."""

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from cdeck.workflows import starting_points

DOCS = Path(__file__).parents[2] / "docs" / "workflows"
IDS = ["triage", "triage-local", "trivial", "small", "implement", "breakdown"]

pytestmark = pytest.mark.usefixtures("web_project")


def listed(client: TestClient) -> dict[str, dict]:
    response = client.get("/api/starting-points")
    assert response.status_code == 200, response.text
    return {point["id"]: point for point in response.json()}


def test_every_shipped_reference_file_is_listed_in_order(client: TestClient):
    assert list(listed(client)) == IDS


@pytest.mark.parametrize("starting_point_id", IDS)
def test_each_is_the_reference_file_and_says_what_it_does(
    client: TestClient, starting_point_id: str
):
    shipped = starting_points.TEMPLATES / f"{starting_point_id}.yaml"
    assert shipped.read_bytes() == (DOCS / f"{starting_point_id}.yaml").read_bytes()

    description = yaml.safe_load(shipped.read_text())["description"]
    assert description.strip()
    assert listed(client)[starting_point_id]["description"] == " ".join(description.split())


def test_the_needs_are_worked_out_from_the_file(client: TestClient):
    points = listed(client)

    assert points["triage"]["needs"] == {
        "skills": ["mattpocock-skills:triage"],
        "grants": ["python"],
        "parallel_sessions": False,
    }
    assert points["small"]["needs"]["parallel_sessions"] is True
    assert points["small"]["needs"]["skills"] == [
        "mattpocock-skills:triage",
        "mattpocock-skills:implement",
        "mattpocock-skills:code-review",
        "mattpocock-skills:pr",
    ]
    assert points["breakdown"]["needs"]["skills"][:3] == [
        "breakdown-grill",
        "breakdown-spec",
        "breakdown-tickets",
    ]
    assert points["breakdown"]["needs"]["parallel_sessions"] is True


def test_a_file_that_delegates_or_changes_nothing_needs_no_Parallel_Sessions(
    client: TestClient,
):
    assert listed(client)["triage-local"]["needs"]["parallel_sessions"] is False


@pytest.mark.parametrize("starting_point_id", IDS)
def test_the_text_served_is_the_bytes_of_the_reference_file(
    client: TestClient, starting_point_id: str
):
    response = client.get(f"/api/starting-points/{starting_point_id}")

    assert response.status_code == 200, response.text
    assert response.content == (DOCS / f"{starting_point_id}.yaml").read_bytes()


@pytest.mark.parametrize("unknown", ["nope", "..%2Fstarting_points", "triage.yaml"])
def test_an_unknown_id_answers_404(client: TestClient, unknown: str):
    assert client.get(f"/api/starting-points/{unknown}").status_code == 404
