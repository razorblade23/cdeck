"""The merge of a Parent Task's Pull request is recorded on the Child Tasks already in Done whose
work it held, at any depth (ADR-0040), asking git with no write lock held.
"""

import sqlite3
from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import dispatched
from test_blockers import block
from test_delegate_steps import children_commit  # noqa: F401  (an autouse fixture)
from test_merge_finishes_children import (  # noqa: F401  (the fixtures)
    columns,
    merge,
    project,
    run_children,
    task_of,
)
from test_run_children import family, label
from test_sync import sync
from test_tasks import make_task
from test_unmerged_blockers import AGENT, GATE, finish, looked
from workflow_helpers import write_workflow


class Probing:
    """A FakeGit whose commit questions note whether the database's write lock was free."""

    def __init__(self, git: FakeGit, database: Path) -> None:
        self.git = git
        self.database = database
        self.locked: list[bool] = []

    def __getattr__(self, name: str):
        return getattr(self.git, name)

    def _probe(self) -> None:
        probe = sqlite3.connect(self.database, timeout=0, isolation_level=None)
        try:
            probe.execute("BEGIN IMMEDIATE")
            probe.execute("ROLLBACK")
            self.locked.append(False)
        except sqlite3.OperationalError:
            self.locked.append(True)
        finally:
            probe.close()

    def commit_contains(self, *args):
        self._probe()
        return self.git.commit_contains(*args)

    def has_commit(self, *args):
        self._probe()
        return self.git.has_commit(*args)


@pytest.mark.file_database
def test_git_is_asked_with_no_write_lock_held_about_the_children_in_done(
    client: TestClient,
    project: dict,  # noqa: F811
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    parent, kids = family(client, project, None, None)
    run_children(client, parent, claude, 2)
    write_workflow(workflows, "go", GATE.format(project=project["name"]))
    for kid in kids:
        finish(client, kid["id"], headers=AGENT)
    waiting = make_task(client, project["id"], "next up")
    assert block(client, waiting["id"], kids[0]["id"]).status_code == 200
    run = dispatched(client, waiting["id"], "go")
    assert looked(client, run["id"])["queued_for"] == "task_blocked"
    merge(client, github, git, tmp_path, parent)
    probing = Probing(git, tmp_path / "cdeck.db")
    client.app.state.git = probing  # type: ignore[attr-defined]

    sync(client, project["id"])

    assert probing.locked, "git was never asked"
    assert not any(probing.locked)
    assert looked(client, run["id"])["state"] == "at_gate"


def test_a_merge_is_recorded_on_a_grandchild_in_done_that_a_child_held_when_combined(
    client: TestClient,
    project: dict,  # noqa: F811
    github: FakeGitHub,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    grand = make_task(client, project["id"], "the biggest one")
    middle = make_task(client, project["id"], "the middle one", parent_id=grand["id"])
    small = make_task(client, project["id"], "the small one", parent_id=middle["id"])
    for task in (middle, small):
        label(client, task["id"])
    run_children(client, middle, claude, 1)  # the small one combined into the middle one
    finish(client, small["id"], headers=AGENT)
    run_children(client, grand, claude, 1)  # the middle one combined into the biggest
    write_workflow(workflows, "go", GATE.format(project=project["name"]))
    waiting = make_task(client, project["id"], "next up")
    assert block(client, waiting["id"], small["id"]).status_code == 200
    run = dispatched(client, waiting["id"], "go")
    assert looked(client, run["id"])["queued_for"] == "task_blocked"
    merge(client, github, git, tmp_path, grand)

    sync(client, project["id"])

    assert looked(client, run["id"])["state"] == "at_gate"
