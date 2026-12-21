"""The reference Workflows breakdown, implement, triage and triage-local are version 2 files
(T-912), with the shape they had as version 1, and each is the Starting point shipped."""

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import install_unverified, listed
from worktree_helpers import updated

from cdeck.workflows import starting_points

DOCS = Path(__file__).parents[2] / "docs" / "workflows"
NAMES = ["breakdown", "implement", "triage", "triage-local"]


@pytest.mark.parametrize("name", NAMES)
def test_the_file_is_version_2_and_is_the_starting_point(name: str) -> None:
    text = (DOCS / f"{name}.yaml").read_text()

    assert yaml.safe_load(text)["version"] == 2
    assert (starting_points.TEMPLATES / f"{name}.yaml").read_text() == text
    assert "Guard" not in yaml.dump(yaml.safe_load(text)["steps"])


@pytest.mark.parametrize("name", ["breakdown", "implement"])
def test_a_version_2_file_is_usable_for_a_task(
    client: TestClient, tmp_path: Path, workflows: Path, name: str
) -> None:
    for each in ("breakdown", "implement"):
        install_unverified(DOCS / f"{each}.yaml", workflows)
    repository = tmp_path / "repository"
    client.app.state.git.make_repository(repository)
    project = make_project(client, repository, "cdeck")
    updated(client, project["id"], parallel_sessions=True)
    task = make_task(client, project["id"], "Big thing", body="Many parts.")

    entries = {e["id"]: e for e in listed(client, task["id"])}

    assert entries[name]["usable"] is True, entries[name]["unusable_reason"]
