"""The reference Workflows breakdown, implement, triage and triage-local are version 2 files
(T-912), and each is the Starting point shipped. implement, triage and triage-local keep the shape
they had as version 1; breakdown is flat, with Guards and a Repeat (T-915)."""

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_backends import add as add_backend
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import install_unverified, listed
from worktree_helpers import updated

from cdeck.workflows import starting_points

DOCS = Path(__file__).parents[2] / "docs" / "workflows"
NAMES = ["breakdown", "implement", "triage", "triage-local"]
UNCHANGED = ["implement", "triage", "triage-local"]


def walked(steps: list[dict]):
    """Every Step of the list, those inside a Condition's cases and otherwise or a Repeat too."""
    for step in steps:
        yield step
        for branch in (step.get("cases") or {}).values():
            yield from walked(branch)
        yield from walked(step.get("otherwise") or [])
        yield from walked(step.get("steps") or [])


@pytest.mark.parametrize("name", NAMES)
def test_the_file_is_version_2_and_is_the_starting_point(name: str) -> None:
    text = (DOCS / f"{name}.yaml").read_text()

    assert yaml.safe_load(text)["version"] == 2
    assert (starting_points.TEMPLATES / f"{name}.yaml").read_text() == text


@pytest.mark.parametrize("name", UNCHANGED)
def test_the_file_keeps_its_version_1_shape(name: str) -> None:
    steps = list(walked(yaml.safe_load((DOCS / f"{name}.yaml").read_text())["steps"]))

    assert [s for s in steps if "guard" in s] == []
    assert [s for s in steps if s.get("type") == "repeat"] == []


@pytest.mark.parametrize("name", NAMES)
def test_a_version_2_file_is_usable_for_a_task(
    client: TestClient, tmp_path: Path, workflows: Path, name: str
) -> None:
    add_backend(client)  # For triage-local.
    for each in NAMES:
        install_unverified(DOCS / f"{each}.yaml", workflows)
    repository = tmp_path / "repository"
    client.app.state.git.make_repository(repository)
    project = make_project(client, repository, "cdeck")
    updated(client, project["id"], parallel_sessions=True)
    task = make_task(client, project["id"], "Big thing", body="Many parts.")

    entries = {e["id"]: e for e in listed(client, task["id"])}

    assert entries[name]["usable"] is True, entries[name]["unusable_reason"]
