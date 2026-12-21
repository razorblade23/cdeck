"""The versions of the Workflow file format: `version: 2` admits all of version 1, and a version 1
file that uses what only version 2 has is refused with a problem that says so (ADR-0063).
"""

from pathlib import Path

import pytest
import stand_in_claude
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from test_projects import make_project
from test_tasks import make_task
from test_workflow_error_location import validate
from test_workflow_validation import only_entry
from workflow_helpers import write_workflow

AGENT = "  - {id: a, type: agent, changes_files: false, prompt: Hi}\n"
BRANCHED = (
    "  - id: c\n    type: condition\n    value: a.b\n    cases:\n      x:\n"
    "        - {id: g, type: gate, message: Go, answers: [go, no], %s}\n"
    "    otherwise: []\n"
)


def flow(version: int, steps: str) -> str:
    return f"version: {version}\nprojects: [mine]\nsteps:\n{steps}"


def test_a_version_2_file_with_only_version_1_keys_is_usable(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    entry = only_entry(client, tmp_path, workflows, flow(2, AGENT))

    assert entry["usable"] is True


@pytest.mark.parametrize(
    "steps",
    [
        AGENT.replace("}", ", guard: x}"),
        BRANCHED % "guard: x",
        "  - {id: r, type: repeat}\n",
    ],
)
def test_a_version_1_file_using_version_2_is_unusable_and_says_to_use_version_2(
    client: TestClient, tmp_path: Path, workflows: Path, steps: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, flow(1, steps))

    assert entry["usable"] is False
    assert "Use version 2" in entry["unusable_reason"]


@pytest.mark.parametrize(
    ("steps", "step", "field"),
    [
        (AGENT.replace("}", ", guard: x}"), [0], ["guard"]),
        (AGENT + "  - {id: r, type: repeat}\n", [1], ["type"]),
        (BRANCHED % "guard: x", [0, 0, 0], ["guard"]),
    ],
)
def test_the_problem_points_at_the_place_in_the_file(
    client: TestClient, workflows: Path, steps: str, step: list, field: list
) -> None:
    found = validate(client, workflows, flow(1, steps))

    assert "Use version 2" in found["error"]
    assert found["location"] == {"step": step, "field": field}


@pytest.mark.parametrize("version", ["3", "true", "'2'"])
def test_a_version_that_is_neither_1_nor_2_is_unusable(
    client: TestClient, tmp_path: Path, workflows: Path, version: str
) -> None:
    text = flow(1, AGENT).replace("version: 1", f"version: {version}")

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert "version" in entry["unusable_reason"]


def test_the_published_schema_has_version_2(client: TestClient) -> None:
    schema = client.get("/api/workflow-schema").json()

    assert schema["properties"]["version"]["enum"] == [1, 2]


def test_a_run_of_a_version_2_file_behaves_as_the_same_file_on_version_1(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    stand_in_claude.script(
        claude, lines=[stand_in_claude.init([]), stand_in_claude.result({"ok": True})]
    )
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    steps = AGENT + "  - {id: n, type: notify, message: Done}\n"
    runs = {}
    for version in (1, 2):
        write_workflow(workflows, f"v{version}", flow(version, steps))
        run = finished(client, dispatched(client, task["id"], f"v{version}")["id"], timeout=60)
        runs[version] = [(s["key"], s["state"]) for s in run["steps"]], run["state"]

    assert runs[1] == runs[2]
    assert runs[2][1] == "completed"
