"""A test that doesn't ask for the `workflows` fixture reaches no Workflow files, above all not the
user's own. No test here asks for it.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty home. Were `XDG_CONFIG_HOME` not set for the run, cdeck would fall back to here
    and not to the user's. A value from the shell stops the test before it can touch anything.
    """
    directory = tmp_path / "home"
    directory.mkdir()
    monkeypatch.setenv("HOME", str(directory))
    assert os.environ.get("XDG_CONFIG_HOME") == os.devnull
    return directory


def test_creating_a_workflow_file_writes_nothing(
    home: Path, client: TestClient, web_project: None
) -> None:
    response = client.post("/api/workflow-files", json={"id": "mine", "projects": ["web"]})

    assert response.status_code == 409
    assert response.json()["reason"] == "write_failed"
    assert list(home.iterdir()) == []


def test_listing_leaves_out_the_users_workflow_files(home: Path, client: TestClient) -> None:
    directory = home / ".config" / "cdeck" / "workflows"
    directory.mkdir(parents=True)
    (directory / "mine.yaml").write_text("name: Mine\n")

    response = client.get("/api/workflows")

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.heavy
def test_a_started_process_gets_the_value(home: Path) -> None:
    printed = subprocess.run(
        [sys.executable, "-c", "from cdeck.data_dir import config_directory as d; print(d())"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    assert printed.strip() == os.path.join(os.devnull, "cdeck")
