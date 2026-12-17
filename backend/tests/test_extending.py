"""Extending a running Agent step's Time limit (ADR-0044): the real supervisor and the stand-in
`claude`, over the Runs API, and the Notification near the limit.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import attempt_directory, get_run
from sqlmodel import Session
from test_steering import attempt_of, log, steerable_run, until
from test_web_push import register

from cdeck.workflows import extending, records
from cdeck.workflows.models import Attempt


def extend_request(client: TestClient, run_id: int, minutes: Any, attempt_id: int | None = None):
    if attempt_id is None:
        attempt_id = attempt_of(client, run_id)["id"]
    return client.post(
        f"/api/runs/{run_id}/extend", json={"attempt_id": attempt_id, "minutes": minutes}
    )


def refused(client: TestClient, run: dict, reason: str, status: int = 409, **kwargs: Any) -> None:
    before = attempt_of(client, run["id"])["limits"]
    response = extend_request(client, run["id"], kwargs.get("minutes", 15), kwargs.get("attempt"))
    assert response.status_code == status, response.text
    if status == 409:
        assert response.json()["reason"] == reason
        assert response.json()["message"]
    assert not (attempt_directory(run) / extending.LIMIT_FILE).exists()
    assert attempt_of(client, run["id"])["limits"] == before


def test_more_time_raises_the_stored_limit_and_the_supervisor_logs_each_extension(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    attempt = attempt_of(client, run["id"])
    assert attempt["can_extend"] is True
    limit = attempt["limits"]["minutes"]

    response = extend_request(client, run["id"], 15)
    assert response.status_code == 200, response.text
    assert response.json()["steps"][0]["attempts"][0]["limits"]["minutes"] == limit + 15
    until(lambda: [e for e in log(client, run["id"]) if e["kind"] == "time_limit_extended"])
    after = extend_request(client, run["id"], 30).json()

    assert after["steps"][0]["attempts"][0]["limits"]["minutes"] == limit + 45
    file = json.loads((attempt_directory(run) / extending.LIMIT_FILE).read_text())
    assert file == {"minutes": limit + 45}
    extended = until(
        lambda: (
            (
                found := [
                    (e["minutes_added"], e["minutes"])
                    for e in log(client, run["id"])
                    if e["kind"] == "time_limit_extended"
                ]
            )
            and len(found) == 2
            and found
        )
    )
    assert extended == [(15, limit + 15), (30, limit + 45)]
    [item] = client.get("/api/desk").json()["in_progress"]
    assert item["time_limit_minutes"] == limit + 45
    assert item["attempt_started_at"]
    # Other limits are as they were.
    assert {
        k: v for k, v in after["steps"][0]["attempts"][0]["limits"].items() if k != "minutes"
    } == {k: v for k, v in attempt["limits"].items() if k != "minutes"}


def test_an_attempt_of_an_older_supervisor_offers_and_takes_no_extension(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    directory = attempt_directory(run)
    status = records.read_json(directory, "status.json")
    status.pop("extending")
    (directory / "status.json").write_text(json.dumps(status))

    attempt = attempt_of(client, run["id"])
    assert (attempt["can_extend"], attempt["extend_blocked"]) == (False, None)
    refused(client, run, "extending_unsupported")


def test_a_step_being_cancelled_shows_why_it_cannot_be_given_more_time(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    (attempt_directory(run) / "cancel").write_text("user")

    attempt = attempt_of(client, run["id"])
    assert attempt["can_extend"] is False
    assert "cancelled" in attempt["extend_blocked"]
    refused(client, run, "step_stopping")


def test_an_extension_for_another_attempt_than_the_running_one_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)

    refused(client, run, "attempt_superseded", attempt=attempt_of(client, run["id"])["id"] + 1000)


@pytest.mark.parametrize("minutes", [0, -5, extending.MAX_MINUTES + 1, "lots"])
def test_an_extension_out_of_bounds_is_refused(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, minutes: Any
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)

    refused(client, run, "", status=422, minutes=minutes)


def test_an_ended_step_offers_and_takes_no_extension(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    run = steerable_run(client, tmp_path, workflows, claude)
    client.post(f"/api/runs/{run['id']}/cancel")
    until(lambda: get_run(client, run["id"])["state"] == "cancelled")

    assert attempt_of(client, run["id"])["can_extend"] is False
    response = extend_request(client, run["id"], 15)
    assert response.status_code == 409
    assert response.json()["reason"] == "not_extendable"


def running_attempt(directory: Path, minutes_ago: float, limit: float) -> Attempt:
    started = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return Attempt(
        step_id=1,
        number=1,
        directory=str(directory),
        limits={"minutes": limit, "usd": 5},
        started_at=started,
    )


@pytest.mark.parametrize(
    ("used", "limit", "near"),
    [
        (49, 60, False),
        (50.5, 60, True),  # ten minutes or less
        (23, 30, False),
        (24.5, 30, True),  # a fifth of a limit under 50
        (100, 200, False),
        (190.5, 200, True),
    ],
)
def test_near_the_limit_is_ten_minutes_or_a_fifth_of_a_short_limit(
    used: float, limit: float, near: bool
) -> None:
    assert extending.near_limit(used, limit) is near


def test_one_notification_per_attempt_near_its_limit_armed_again_by_an_extension_out_of_range(
    tmp_path: Path,
) -> None:
    attempt = running_attempt(tmp_path, minutes_ago=39, limit=50)
    assert extending.near_limit_text(attempt, "implement") is None  # 11 min left of 50: not yet

    attempt = running_attempt(tmp_path, minutes_ago=42.5, limit=60)
    assert extending.near_limit_text(attempt, "implement") is None  # 17 min left

    attempt = running_attempt(tmp_path, minutes_ago=52, limit=60)
    assert extending.near_limit_text(attempt, "implement") == "8 min of 60 min left on implement"
    assert extending.near_limit_text(attempt, "implement") is None  # only once

    extending.extended(attempt, 15)
    assert attempt.limits == {"minutes": 75, "usd": 5}
    assert extending.near_limit_text(attempt, "implement") is None  # 23 min left
    attempt.started_at -= timedelta(minutes=15)
    assert extending.near_limit_text(attempt, "implement") == "8 min of 75 min left on implement"


def test_an_extension_that_leaves_the_step_near_its_limit_does_not_arm_it_again(
    tmp_path: Path,
) -> None:
    attempt = running_attempt(tmp_path, minutes_ago=56, limit=60)
    assert extending.near_limit_text(attempt, "implement")

    extending.extended(attempt, 5)  # 9 min left: still near

    assert extending.near_limit_text(attempt, "implement") is None


def test_an_attempt_that_is_stopping_or_past_its_limit_does_not_notify(tmp_path: Path) -> None:
    assert extending.near_limit_text(running_attempt(tmp_path, 61, 60), "implement") is None
    (tmp_path / "cancel").write_text("user")
    assert extending.near_limit_text(running_attempt(tmp_path, 55, 60), "implement") is None


def test_a_step_near_its_limit_notifies_once_naming_the_task_and_the_step(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    push_sender: FakePushSender,
) -> None:
    register(client)
    run = steerable_run(client, tmp_path, workflows, claude)
    attempt = attempt_of(client, run["id"])
    limit = attempt["limits"]["minutes"]
    with Session(client.app.state.engine) as db:
        row = db.get(Attempt, attempt["id"])
        row.started_at = datetime.now(UTC) - timedelta(minutes=limit - 5)
        db.add(row)
        db.commit()

    def notified() -> list[dict]:
        client.app.state.runs.look()
        return [json.loads(p) for _, p in push_sender.sent]

    [message] = until(notified)
    assert message["event"] == "time_limit"
    assert message["run_id"] == run["id"]
    assert message["text"] == f"5 min of {limit} min left on {run['steps'][0]['key']}"
    client.app.state.runs.look()
    assert len(push_sender.sent) == 1
