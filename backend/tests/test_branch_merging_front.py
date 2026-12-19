"""The front of the merging steps (ADR-0055) over a Combine step that an Agent resolves: two
Children, one Conflict between them and the Parent's branch, a scripted Agent and the Gate, read
back through the front's record API. Git is `FakeGit`; the step is carried out by the Run, and no
request is made but to set the Parent up and look at it.
"""

from pathlib import Path

import pytest
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_combine_resolutions import GATE, TELL, Parent, resolving
from test_combine_steps import step_of
from test_delegate_steps import children_commit  # noqa: F401  (an autouse fixture)

from cdeck.workflows.branch_merging import CombineMerge, Combining, combining_of, merge_of
from cdeck.workflows.models import Attempt, Step


@pytest.fixture
def parent(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> Parent:
    return Parent(client, git, session_host, tmp_path, workflows, claude)


def test_the_front_reads_what_a_resolved_conflict_left_at_the_gate(
    client: TestClient, parent: Parent
) -> None:
    parent.begin(resolving("a.txt"), after=TELL)
    parent.conflict(1, "a.txt")

    at_gate = parent.settled("at_gate")

    assert at_gate["gate"]["step_key"] == GATE
    assert step_of(at_gate, "combine")["state"] == "waiting"
    with Session(client.app.state.engine) as db:
        step = db.exec(select(Step).where(Step.run_id == parent.id, Step.type == "combine")).one()
        [attempt] = db.exec(select(Attempt).where(Attempt.step_id == step.id)).all()

        combining = combining_of(step)
        merge = merge_of(attempt)

    assert isinstance(combining, Combining)
    assert (combining.branch, combining.start) == (parent.branch, parent.start)
    assert combining.left_at == parent.head
    # The three children are merged: the Agent's merge is the one that is resolved.
    assert [m["child_branch"] for m in combining.merges] == parent.child_branches
    [resolution] = combining.resolved
    assert resolution["files"] == ["a.txt"]
    assert (combining.open, combining.waits) == (False, False)
    assert isinstance(merge, CombineMerge)
    assert (merge.branch, merge.child_branch) == (parent.branch, parent.child_branches[1])
    assert merge.conflict.paths == ["a.txt"]
