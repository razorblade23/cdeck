"""The front of the merging steps (ADR-0055) over a Combine step that an Agent resolves: two
Children, one Conflict between them and the Parent's branch, a scripted Agent and the Gate, read
back through the front's record API. Git is `FakeGit`; the step is carried out by the Run, and no
request is made but to set the Parent up and look at it.
"""

import time
from pathlib import Path

import pytest
from creating_helpers import blocked_flow_items
from fake_git import FakeGit
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from step_context import StepContext
from test_blockers_resolve import Clash
from test_blockers_resolve import resolving as blockers_resolving
from test_combine_resolutions import GATE, TELL, Parent, resolving
from test_combine_steps import combining, go, step_of, tips_of_children
from test_delegate_steps import children_commit  # noqa: F401  (an autouse fixture)
from test_several_blockers import branch_of

from cdeck.workflows.branch_merging import (
    CombineMerge,
    Combining,
    carry_out,
    combining_of,
    merge_of,
)
from cdeck.workflows.models import Attempt, Run, Step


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


@pytest.fixture
def clash(
    client: TestClient,
    git: FakeGit,
    session_host: FakeSessionHost,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> Clash:
    return Clash(client, git, session_host, tmp_path, workflows, claude)


def a_blockers_step(client: TestClient, clash: Clash) -> tuple[StepContext, int, int]:
    """The step that merges the blockers, added to the Run of the last piece by hand, as a Retry
    does, once its Task's Session is over. Returns the context, the Run's and the step's id.
    """
    clash.host.end(clash.last["task_id"])
    with Session(client.app.state.engine) as db:
        run = db.get_one(Run, clash.last["id"])
        steps = list(db.exec(select(Step).where(Step.run_id == run.id)))
        step = Step(
            run_id=run.id,
            key="cdeck:blockers:2",
            position=len(steps),
            type="blockers",
            definition={"id": "cdeck:blockers:2", "type": "blockers", "label": "Merging blockers"},
        )
        db.add(step)
        run.state = "running"
        db.commit()
        return StepContext(client), run.id, step.id


def test_the_blockers_step_with_nothing_to_resolve_is_gone_and_sets_the_base(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, blockers_resolving("a.txt"))
    clash.git.conflicts.clear()  # the pieces merge cleanly after all
    ctx, run_id, step_id = a_blockers_step(client, clash)

    with Session(client.app.state.engine) as db:
        run, step = db.get_one(Run, run_id), db.get_one(Step, step_id)
        assert carry_out(ctx, db, run, step) is True

        db.refresh(run)
        assert db.get(Step, step_id) is None  # nothing conflicted: no step to show
        assert run.base == clash.git.branches_of(clash.tmp_path)[branch_of(client, clash.last)]
        assert [
            s for s in db.exec(select(Step).where(Step.run_id == run_id)) if s.type == "gate"
        ] == []
    assert ctx.outcomes == []  # it neither failed nor succeeded


def test_the_blockers_step_resolves_a_conflict_with_no_gate_and_sets_the_base_after_it(
    client: TestClient, clash: Clash
) -> None:
    clash.begin({1: ["a.txt"]}, blockers_resolving("a.txt"))

    done = clash.settled("completed")

    assert done["gate"] is None
    assert [s["type"] for s in done["steps"] if s["type"] in ("gate", "blockers")] == ["blockers"]
    with Session(client.app.state.engine) as db:
        run = db.get_one(Run, clash.last["id"])
        [merge] = list(clash.git.messages)
        assert run.base == merge


def test_the_combine_step_with_no_resolve_fails_on_a_conflict_with_nothing_changed(
    client: TestClient,
    git: FakeGit,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    run = combining(client, tmp_path, workflows, claude, plan=blocked_flow_items(None, 0, 1))
    go(client, run)
    ctx = StepContext(client)
    deadline = time.monotonic() + 60
    with Session(client.app.state.engine) as db:
        row = db.get_one(Run, run["id"])
        while (
            step := db.exec(
                select(Step).where(Step.run_id == row.id, Step.key == "combine")
            ).first()
        ) is None:
            assert time.monotonic() < deadline, "The Run did not reach the Combine step"
            client.app.state.runs.look()
            time.sleep(0.05)
            db.rollback()

        git.conflicts[tips_of_children(client, git, tmp_path, run)[2]] = ["a.txt"]
        before = git.branches_of(tmp_path)

        assert carry_out(ctx, db, row, step) is True

    assert ctx.outcomes == [("fail", "combine", "combine_conflict")]
    assert git.merged == []
    after = git.branches_of(tmp_path)  # the Parent's branch is made for the step, unmerged
    assert {name: after[name] for name in before} == before
