"""The reference local Triage Workflow, as shipped in `docs/workflows/triage-local.yaml`: the
reference Triage Workflow with one Model step on a local Backend (ADR-0028)."""

import re
import shutil
from pathlib import Path

import yaml
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from test_backends import add
from test_triage_pipeline import a_triaged_issue
from workflow_helpers import listed

DOCS = Path(__file__).parents[2] / "docs"
LOCAL = DOCS / "workflows" / "triage-local.yaml"
REFERENCE = DOCS / "workflows" / "triage.yaml"
RESEARCH = DOCS / "research" / "local-triage.md"


def steps(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text())["steps"]


def researched_prompt() -> str:
    text = RESEARCH.read_text().split("## The revised prompt")[1]
    block = re.search(r"```text\n(.*?)\n```", text, re.S)
    assert block
    return block.group(1).replace("{issue}", "{{ issue }}")


def test_it_has_one_model_step_on_the_local_backend_with_the_researched_prompt() -> None:
    first = steps(LOCAL)[0]

    assert first["type"] == "model"
    assert first["backend"] == "local"
    assert first["prompt"].strip() == researched_prompt().strip()


def test_it_keeps_the_schema_ask_track_and_branches_of_the_reference_workflow() -> None:
    local, reference = steps(LOCAL), steps(REFERENCE)

    for key in ("output", "ask", "track", "id"):
        assert local[0][key] == reference[0][key]
    assert local[1:] == reference[1:]
    assert len(local) == len(reference)


def test_it_is_valid_when_the_local_backend_is_set_and_invalid_when_it_is_not(
    client: TestClient, github: FakeGitHub, tmp_path: Path, workflows: Path
) -> None:
    _, task = a_triaged_issue(client, github, tmp_path, workflows)
    (workflows / "triage.yaml").unlink()
    shutil.copy(LOCAL, workflows / "triage-local.yaml")

    [entry] = listed(client, task["id"])
    assert entry["usable"] is False and "'local'" in entry["unusable_reason"]

    add(client)
    [entry] = listed(client, task["id"])
    assert entry["usable"] is True, entry["unusable_reason"]
