"""The front of the merging steps (ADR-0055) over a Combine step that an Agent resolves: two
Children, one Conflict between them and the Parent's branch, a scripted Agent and the Gate, read
back through the front's record API. Git is `FakeGit`; the step is carried out by the Run, and no
request is made but to set the Parent up and look at it.
"""

import time
from dataclasses import replace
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

from cdeck.workflows import branch_merging as merging
from cdeck.workflows import cancelling as cancelling_module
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


# --- the lifecycle verbs (T-800) ----------------------------------------------------------------


class AtTheGate:
    """The Parent Run of `parent`, At the Gate of its Combine step, with a context to call the
    front's verbs with, in a database session of its own.
    """

    def __init__(self, client: TestClient, parent: Parent) -> None:
        parent.begin(resolving("a.txt"))
        parent.conflict(1, "a.txt")
        parent.settled("at_gate")
        self.parent, self.ctx = parent, StepContext(client)
        self.db = Session(client.app.state.engine)
        self.run = self.db.get_one(Run, parent.id)
        self.step = self.db.exec(
            select(Step).where(Step.run_id == self.run.id, Step.type == "combine")
        ).one()
        self.gate = self.db.exec(
            select(Step).where(Step.run_id == self.run.id, Step.key == GATE)
        ).one()
        self.attempt = self.db.exec(select(Attempt).where(Attempt.step_id == self.step.id)).one()

    def merged(self) -> bool:
        return self.parent.head != self.parent.start


@pytest.fixture
def at_gate(client: TestClient, parent: Parent):
    at = AtTheGate(client, parent)
    yield at
    at.db.close()


def test_cancelling_a_run_at_the_gate_puts_the_branch_back_once_the_run_is_cancelled(
    at_gate: AtTheGate,
) -> None:
    assert at_gate.merged()

    held = merging.cancelling(at_gate.ctx, at_gate.db, at_gate.run)
    assert held is not None and held.id == at_gate.step.id
    assert at_gate.merged()  # not before the Run is cancelled
    cancelling_module.cancel_run(at_gate.db, at_gate.run, cancelling_module.USER)
    merging.cancelled(at_gate.ctx, held)

    assert not at_gate.merged()
    assert at_gate.parent.git.unfinished_work(str(at_gate.parent.path)) is None


def test_cancelling_a_run_with_no_merge_to_put_back_holds_no_step(
    client: TestClient, parent: Parent
) -> None:
    parent.begin()
    with Session(client.app.state.engine) as db:
        run = db.get_one(Run, parent.id)
        assert merging.cancelling(StepContext(client), db, run) is None


def test_cancelling_notes_what_the_gate_said_of_the_branch(at_gate: AtTheGate) -> None:
    assert "moved" not in (at_gate.gate.definition or {})

    merging.cancelling(at_gate.ctx, at_gate.db, at_gate.run)

    assert at_gate.gate.definition["tip"] == at_gate.parent.head  # type: ignore[index]
    assert at_gate.gate.definition["moved"] is False  # type: ignore[index]


def test_failing_the_step_puts_the_branch_back_and_widens_the_texts(at_gate: AtTheGate) -> None:
    reason, message, texts = merging.failing(
        at_gate.ctx, at_gate.step, "combine_conflict", "Not like that.", {"base": "text"}
    )

    assert reason == "combine_conflict"
    assert message is not None and message.startswith("Not like that. ")
    assert at_gate.parent.start in message
    assert texts["base"] == "text"
    assert texts["combine_conflict"] == "The Child Runs' branches do not merge."
    assert not at_gate.merged()


def test_failing_a_put_back_that_fails_names_branch_not_restored(at_gate: AtTheGate) -> None:
    at_gate.parent.git.put_back_fails = True

    reason, message, texts = merging.failing(
        at_gate.ctx, at_gate.step, "combine_conflict", "Not like that.", {}
    )

    assert reason == "branch_not_restored"
    assert message is not None and "Not like that." in message
    assert "do not merge" in message  # the first reason's text is kept in the message
    assert "could not be put back" in texts["branch_not_restored"]


def test_failing_a_step_that_holds_no_branch_changes_nothing() -> None:
    step = Step(run_id=1, key="a", position=0, type="agent")

    assert merging.failing(None, step, "error_result", "m", {"a": "b"}) == (  # type: ignore[arg-type]
        "error_result",
        "m",
        {"a": "b"},
    )


def test_a_no_at_the_gate_puts_the_branch_back_and_fails_the_step(at_gate: AtTheGate) -> None:
    at_gate.gate.output = {"answer": "no", "note": ""}
    at_gate.gate.state = "succeeded"

    merging.gate_answered(at_gate.ctx, at_gate.db, at_gate.run, at_gate.gate, "combine")

    assert at_gate.ctx.outcomes == [("fail", "combine", "combine_conflict")]
    assert at_gate.step.state == "failed"
    assert "answered no" in (at_gate.step.failure_message or "")
    assert not at_gate.merged()


def test_a_go_at_the_gate_gives_the_step_its_result(at_gate: AtTheGate) -> None:
    at_gate.gate.output = {"answer": "go", "note": ""}
    at_gate.gate.state = "succeeded"

    merging.gate_answered(at_gate.ctx, at_gate.db, at_gate.run, at_gate.gate, "combine")

    assert [o[:2] for o in at_gate.ctx.outcomes] == [("succeed", "combine")]
    assert at_gate.step.output["tip"] == at_gate.parent.head  # type: ignore[index]
    assert at_gate.merged()


def test_the_stop_sweep_puts_back_the_branch_of_a_cancelled_step_and_names_its_task(
    at_gate: AtTheGate,
) -> None:
    cancelling_module.cancel_run(at_gate.db, at_gate.run, cancelling_module.USER)
    at_gate.db.flush()
    assert at_gate.merged()  # a Cancel puts nothing back where an Agent may be at work

    assert merging.put_back_awaiting(at_gate.ctx, at_gate.db) == [at_gate.run.task_id]

    assert not at_gate.merged()
    assert merging.put_back_awaiting(at_gate.ctx, at_gate.db) == []


def test_carrying_on_without_answering_fails_the_combine_step_and_puts_the_branch_back(
    at_gate: AtTheGate,
) -> None:
    assert merging.carried_on_unanswered(at_gate.ctx, at_gate.run, at_gate.step, at_gate.attempt)

    assert at_gate.ctx.outcomes == [("fail", "combine", "combine_conflict")]
    assert "You carried on without answering" in (at_gate.step.failure_message or "")
    assert not at_gate.merged()


def test_carrying_on_without_answering_leaves_another_step_to_succeed(at_gate: AtTheGate) -> None:
    other = Step(run_id=1, key="a", position=0, type="agent")

    assert not merging.carried_on_unanswered(at_gate.ctx, at_gate.run, other, at_gate.attempt)
    assert at_gate.ctx.outcomes == []


@pytest.mark.parametrize(
    ("type_", "merges", "blockers"),
    [("combine", True, False), ("blockers", True, True), ("agent", False, False)],
)
def test_the_step_types_the_front_answers_for(type_: str, merges: bool, blockers: bool) -> None:
    step = Step(run_id=1, key="a", position=0, type=type_)

    assert merging.is_merging(step) is merges
    assert merging.merges_blockers(step) is blockers


def a_combine_step(**changes: object) -> Step:
    """A Combine step that holds the branch `b`, as it is saved, with `changes` to the record."""
    step = Step(run_id=1, key="a", position=0, type="combine")
    merging.set_combining(
        step,
        Combining(
            branch="b",
            worktree="/w",
            start="s",
            left_at="s",
            merges=[],
            combined=[],
            left_out=[],
            waits=False,
            open=False,
            resolved=[],
            seen=[],
            **changes,  # type: ignore[arg-type]
        ),
    )
    return step


def test_a_step_holds_the_branch_while_it_has_a_record() -> None:
    bare = Step(run_id=1, key="a", position=0, type="combine")
    assert (merging.holds_branch(bare), merging.waits(bare), merging.undoing(bare)) == (
        False,
        False,
        False,
    )
    assert merging.holds_branch(a_combine_step())
    assert (merging.waits(a_combine_step()), merging.undoing(a_combine_step())) == (False, False)
    assert merging.undoing(a_combine_step(unmerging=True))


def test_a_step_waits_for_a_place_while_its_record_says_so() -> None:
    step = a_combine_step()
    merging.set_combining(step, replace(merging.combining_of(step), waits=True))  # type: ignore[type-var]

    assert merging.waits(step)


def test_a_deleted_task_or_a_done_task_at_the_gate_lets_go_of_the_branch() -> None:
    deleted = a_combine_step()
    merging.task_deleted_or_done(deleted, deleted=True, done_at_gate=False)
    assert deleted.failure_message is None
    assert not merging.holds_branch(deleted)

    done = a_combine_step()
    merging.task_deleted_or_done(done, deleted=False, done_at_gate=True)
    assert done.failure_message == "cdeck left b as it is. It was at s before the step."
    assert not merging.holds_branch(done)

    other = a_combine_step()
    merging.task_deleted_or_done(other, deleted=False, done_at_gate=False)
    assert merging.holds_branch(other)
