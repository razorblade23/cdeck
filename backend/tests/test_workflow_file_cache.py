"""What is kept of a Workflow file between reads is what follows from its text alone, so no answer
is older than the files, settings and paths it is about.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_projects import make_project
from test_tasks import make_task
from track_helpers import pick
from workflow_helpers import MINIMAL, minimal, write_workflow

from cdeck.workflows import files
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.validation_context import ValidationContext


@pytest.fixture
def project(client: TestClient, tmp_path: Path, workflows: Path) -> dict:
    project = make_project(client, tmp_path, "mine")
    make_task(client, project["id"])
    minimal(workflows, "tri", "mine", name="Before")
    assert pick(client, project["id"], triage="tri").is_success
    return project


@pytest.fixture
def parses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The texts parsed from here on."""
    found: list[str] = []
    parse = yaml.load

    def counted(text, *args, **kwargs):
        found.append(text)
        return parse(text, *args, **kwargs)

    monkeypatch.setattr(yaml, "load", counted)
    return found


def answer(client: TestClient, project: dict) -> tuple[str | None, str | None]:
    response = client.get(f"/api/projects/{project['id']}/track-picks")
    assert response.status_code == 200, response.text
    [found] = response.json()
    return found["workflow_name"], found["refusal_reason"]


def test_a_second_unchanged_request_parses_no_file(
    client: TestClient, project: dict, workflows: Path, parses: list[str]
) -> None:
    minimal(workflows, "tri", "mine", name="Counted")
    assert answer(client, project) == ("Counted", None)
    assert len(parses) == 1

    assert answer(client, project) == ("Counted", None)

    assert len(parses) == 1


def test_an_edited_file_counts_at_once(client: TestClient, project: dict, workflows: Path) -> None:
    assert answer(client, project) == ("Before", None)

    minimal(workflows, "tri", "mine", name="Edited and longer")

    assert answer(client, project) == ("Edited and longer", None)


def test_a_file_replaced_with_one_of_the_same_size_and_time_counts_at_once(
    client: TestClient, project: dict, workflows: Path
) -> None:
    assert answer(client, project) == ("Before", None)
    path = workflows / "tri.yaml"
    old = path.stat()

    new = workflows / "new"
    new.write_text(MINIMAL.format(name="Behind", projects="mine"))
    os.utime(new, ns=(old.st_atime_ns, old.st_mtime_ns))
    new.replace(path)

    assert path.stat().st_size == old.st_size
    assert answer(client, project) == ("Behind", None)


def test_a_removed_and_an_added_file_count_at_once(
    client: TestClient, project: dict, workflows: Path
) -> None:
    assert answer(client, project) == ("Before", None)

    (workflows / "tri.yaml").unlink()
    name, reason = answer(client, project)
    assert name is None
    assert "no longer exists" in reason

    minimal(workflows, "tri", "mine", name="Before")
    assert answer(client, project) == ("Before", None)


def test_a_project_the_file_names_counts_as_soon_as_it_is_added(
    client: TestClient, project: dict, workflows: Path, tmp_path: Path
) -> None:
    minimal(workflows, "tri", "mine, other")
    assert "not a Project" in answer(client, project)[1]

    make_project(client, tmp_path, "other")

    assert answer(client, project) == ("tri", None)


GRANTED = """\
version: 1
projects: [mine]
grants:
  docs:
    read: ["{path}"]
steps:
  - id: build
    type: agent
    changes_files: false
    grants: [docs]
    prompt: Read them.
"""


def test_a_read_path_that_comes_to_lead_to_a_protected_place_is_refused_at_once(
    client: TestClient, project: dict, workflows: Path, tmp_path: Path
) -> None:
    (tmp_path / "harmless").mkdir()
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "harmless")
    client.app.state.read_paths = ReadPathPolicy(None, {}, runtime_paths=(str(tmp_path / "run"),))
    write_workflow(workflows, "tri", GRANTED.format(path=link))
    assert answer(client, project) == ("tri", None)

    link.unlink()
    link.symlink_to(tmp_path / "run")

    assert "protected" in answer(client, project)[1]


def context() -> ValidationContext:
    return ValidationContext(frozenset(["mine"]), frozenset(), ReadPathPolicy(None, {}))


def test_what_one_caller_changes_no_other_reader_gets(workflows: Path) -> None:
    minimal(workflows, "tri", "mine")
    first = files.read("tri", context())

    first.document["projects"].append("elsewhere")
    first.document["steps"][0]["answers"].clear()

    second = files.read("tri", context())
    assert second.document["projects"] == ["mine"]
    assert second.document["steps"][0]["answers"] == ["go", "no"]


def test_reads_at_the_same_time_each_get_the_whole_answer(workflows: Path) -> None:
    for number in range(8):
        minimal(workflows, f"w{number}", "mine")

    def read(number: int) -> tuple[str | None, str | None]:
        found = files.read(f"w{number % 8}", context())
        return found.name, found.error

    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(read, range(200)))

    assert found == [(f"w{number % 8}", None) for number in range(200)]
