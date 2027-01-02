# ruff: noqa: F811  (the `clock` fixture is imported, and the tests take it by name)
"""The round of a Merge step that fixes failed checks, carried on directly with a test context
(ADR-0054): a Retry during the read of the check logs drops the look.
"""

import time
from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import get_run
from sqlmodel import Session, select
from step_context import StepContext
from test_combine_steps import step_of
from test_merge_fixing import fail_the_checks, one_round, scene  # noqa: F401
from test_merge_steps import Scene
from test_merge_waiting import Clock, app_clock, clock, look, waits  # noqa: F401

from cdeck.board.models import utcnow
from cdeck.workflows import merge_step
from cdeck.workflows.models import Attempt, Run, Step

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("agent_commits"),
    pytest.mark.usefixtures("tracks_may_merge"),
]


def test_a_step_retried_while_the_check_logs_are_read_is_dropped_and_nothing_is_written(
    clock: Clock,
    scene: Scene,
    github: FakeGitHub,
    claude: Path,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits(scene, github)
    runs = client.app.state.runs
    runs._agent_step_limit = 0  # no place yet: the round waits for its Attempt
    fail_the_checks(scene, clock, claude)
    deadline = time.monotonic() + 30
    while get_run(client, scene.run["id"])["state"] != "queued":
        look(client)
        assert time.monotonic() < deadline
    assert step_of(get_run(client, scene.run["id"]), "merge")["state"] == "running"
    engine = client.app.state.engine
    ctx = StepContext(client)

    def retried_meanwhile(*_args) -> dict[int, str]:
        with Session(engine) as other:  # what a Retry does to the Step: it is begun anew
            [row] = other.exec(
                select(Step).where(Step.run_id == scene.run["id"], Step.key == "merge")
            )
            row.started_at = utcnow()
            other.commit()
        return {}

    monkeypatch.setattr("cdeck.workflows.merge_step.fixing.read_excerpts", retried_meanwhile)
    with Session(engine) as db:
        run = db.get_one(Run, scene.run["id"])
        [step] = db.exec(select(Step).where(Step.run_id == run.id, Step.key == "merge"))
        before = (run.state, dict(step.output or {}))

        assert merge_step.carry_on(ctx, db, run, step) is False

    with Session(engine) as db:
        run = db.get_one(Run, scene.run["id"])
        [step] = db.exec(select(Step).where(Step.run_id == run.id, Step.key == "merge"))
        assert (run.state, dict(step.output or {})) == before
        assert step.output["fixing"]["waits"] is True
        assert db.exec(select(Attempt).where(Attempt.step_id == step.id)).first() is None
    assert ctx.outcomes == []
