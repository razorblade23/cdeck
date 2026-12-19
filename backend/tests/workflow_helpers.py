"""Workflow files for the tests that list and read them."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

# The smallest valid Workflow file for a Project, with a Gate so it touches nothing else.
MINIMAL = """\
version: 1
name: {name}
projects: [{projects}]
steps:
  - id: ask
    type: gate
    message: Go?
    answers: [go, no]
"""

# One that needs an Issue, and one that changes files.
WITH_ISSUE_STEP = """\
version: 1
projects: [{projects}]
steps:
  - id: say
    type: issue
    comment: Thanks
"""

WITH_ISSUE_REFERENCE = """\
version: 1
projects: [{projects}]
steps:
  - id: ask
    type: agent
    changes_files: false
    prompt: |
      Look at this.

      {{{{ issue }}}}
"""

CHANGES_FILES = """\
version: 1
projects: [{projects}]
steps:
  - id: build
    type: agent
    prompt: Build it.
"""


def write_workflow(
    directory: Path, file_id: str, text: str, *, extension: str = ".yaml", **fill: str
) -> Path:
    path = directory / f"{file_id}{extension}"
    path.write_text(text.format(**fill) if fill else text)
    return path


def minimal(directory: Path, file_id: str, projects: str, name: str | None = None) -> Path:
    return write_workflow(directory, file_id, MINIMAL, name=name or file_id, projects=projects)


def install_unverified(shipped: Path, directory: Path) -> None:
    """Copy a shipped Workflow file without its `verify:` blocks, for the tests that walk its paths
    with a stand-in Agent: the fake Worktree has nothing for its lint commands to run on.
    """
    text = re.sub(r"(?m)^( *)verify:\n(?:\1 .*\n)+", "", shipped.read_text())
    (directory / shipped.name).write_text(text)


def listed(client: TestClient, task_id: int) -> list[dict]:
    response = client.get(f"/api/tasks/{task_id}/workflows")
    assert response.status_code == 200, response.text
    return response.json()
