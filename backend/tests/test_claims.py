"""Claims: a Session's hold on a Task, and when it lapses (ADR-0036)."""

from pathlib import Path

import pytest
from cdeck_cli_runner import DEFAULT_ENV, CdeckCli
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from helpers import moved
from run_helpers import dispatch
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from test_tasks import board, make_task
from workflow_helpers import write_workflow

from cdeck.board.claims import TaskClaim

AGENT = {"X-Cdeck-Author": "agent"}


def session_of(task_id: int, *, agent: bool = True) -> dict[str, str]:
    """The headers of a request from the Session on this Task."""
    return {"X-Cdeck-Session": str(task_id), **(AGENT if agent else {})}


def claim(client: TestClient, task_id: int, holder: int | None = None, **kwargs):
    headers = {} if holder is None else session_of(holder)
    return client.post(f"/api/tasks/{task_id}/claim", headers=headers, **kwargs)


def release(client: TestClient, task_id: int, **kwargs):
    return client.delete(f"/api/tasks/{task_id}/claim", **kwargs)


def read(client: TestClient, task_id: int) -> dict:
    return client.get(f"/api/tasks/{task_id}").json()


@pytest.fixture
def trio(client: TestClient, project: dict, session_host: FakeSessionHost) -> tuple[int, int, int]:
    """Two Tasks with a live Session each, and one to Claim."""
    one = make_task(client, project["id"], "one")["id"]
    two = make_task(client, project["id"], "two")["id"]
    target = make_task(client, project["id"], "target")["id"]
    session_host.open(one)
    session_host.open(two)
    return one, two, target


def test_a_task_has_no_claim_at_first(client: TestClient, project: dict) -> None:
    assert make_task(client, project["id"])["claim"] is None


def test_claiming_shows_whose_claim_it_is(client: TestClient, trio) -> None:
    one, _, target = trio

    response = claim(client, target, one)

    assert response.status_code == 200, response.text
    assert response.json()["claim"] == {
        "holder_task_id": one,
        "holder_task_number": one,
        "holder_title": "one",
    }
    assert read(client, target)["claim"]["holder_task_id"] == one


def test_a_claim_shows_on_the_card_in_now_as_in_the_panel(
    client: TestClient, project: dict, trio
) -> None:
    one, _, target = trio
    moved(client, target, "now")
    claim(client, target, one)

    [card] = [t for t in board(client, project["id"])["now"] if t["id"] == target]

    assert card["claim"] == read(client, target)["claim"]
    assert card["claim"]["holder_task_id"] == one


def test_claiming_outside_a_session_is_refused_with_the_reason(client: TestClient, trio) -> None:
    response = claim(client, trio[2])

    assert response.status_code == 409
    assert response.json()["reason"] == "claim_outside_session"
    assert read(client, trio[2])["claim"] is None


def test_claiming_from_a_session_that_is_not_live_is_refused(
    client: TestClient, project: dict, trio
) -> None:
    gone = make_task(client, project["id"], "gone")["id"]

    response = claim(client, trio[2], gone)

    assert response.status_code == 409
    assert response.json()["reason"] == "claim_session_not_live"


def test_claiming_again_from_the_same_session_succeeds(client: TestClient, trio) -> None:
    one, _, target = trio
    claim(client, target, one)

    assert claim(client, target, one).status_code == 200
    assert read(client, target)["claim"]["holder_task_id"] == one


def test_another_session_is_refused_naming_the_task_whose_session_holds_it(
    client: TestClient, trio
) -> None:
    one, two, target = trio
    claim(client, target, one)

    response = claim(client, target, two)

    assert response.status_code == 409
    assert response.json()["reason"] == "task_claimed"
    assert f"T-{one} one" in response.json()["message"]
    assert read(client, target)["claim"]["holder_task_id"] == one


def test_a_task_with_another_live_session_cannot_be_claimed_but_ones_own_can(
    client: TestClient, trio
) -> None:
    one, two, _ = trio

    refused = claim(client, two, one)

    assert refused.status_code == 409
    assert refused.json()["reason"] == "task_has_session"
    assert f"T-{two}" in refused.json()["message"]
    assert read(client, two)["claim"] is None
    assert claim(client, one, one).status_code == 200


def test_two_claims_on_a_task_cannot_both_be_stored(client: TestClient, trio) -> None:
    one, two, target = trio
    with Session(client.app.state.engine) as db:
        db.add(TaskClaim(task_id=target, holder_task_id=one, session_key="a"))
        db.commit()
        db.add(TaskClaim(task_id=target, holder_task_id=two, session_key="b"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_a_claim_lapses_when_its_session_ends_and_another_may_take_it(
    client: TestClient, session_host: FakeSessionHost, trio
) -> None:
    one, two, target = trio
    claim(client, target, one)

    session_host.stop(one)

    assert read(client, target)["claim"] is None
    assert claim(client, target, two).status_code == 200


def test_a_new_session_on_the_same_task_does_not_inherit_the_claim(
    client: TestClient, session_host: FakeSessionHost, trio
) -> None:
    one, two, target = trio
    claim(client, target, one)

    session_host.stop(one)
    session_host.open(one)

    assert read(client, target)["claim"] is None
    assert claim(client, target, two).status_code == 200


def test_claims_are_held_while_the_sessions_cannot_be_queried(
    client: TestClient, session_host: FakeSessionHost, trio
) -> None:
    one, _, target = trio
    claim(client, target, one)
    session_host.stop(one)

    session_host.listing_failure = "tmux is down"

    assert read(client, target)["claim"]["holder_task_id"] == one
    refused = release(client, target, headers=session_of(trio[1]))
    assert refused.status_code == 403
    assert "T-" in refused.json()["message"]


def test_an_agent_cannot_finish_a_claimed_task_while_the_sessions_are_unreadable(
    client: TestClient, session_host: FakeSessionHost, trio
) -> None:
    one, _, target = trio
    claim(client, target, one)
    session_host.listing_failure = "tmux is down"

    response = client.post(f"/api/tasks/{target}/finish", json={}, headers=session_of(trio[1]))

    assert response.status_code == 502
    assert read(client, target)["column"] != "done"


# --- letting go -----------------------------------------------------------------------------


def test_you_can_release_any_claim(client: TestClient, trio) -> None:
    one, _, target = trio
    claim(client, target, one)

    response = release(client, target)

    assert response.status_code == 200
    assert response.json()["claim"] is None


def test_an_agent_releases_only_its_own_sessions_claim(client: TestClient, trio) -> None:
    one, two, target = trio
    claim(client, target, one)

    refused = release(client, target, headers=session_of(two))
    assert refused.status_code == 403
    assert f"T-{one}" in refused.json()["message"]
    assert read(client, target)["claim"]["holder_task_id"] == one

    assert release(client, target, headers=session_of(one)).status_code == 200
    assert read(client, target)["claim"] is None


def test_releasing_a_task_without_a_claim_changes_nothing(client: TestClient, trio) -> None:
    assert release(client, trio[2], headers=session_of(trio[0])).status_code == 200


# --- finishing ------------------------------------------------------------------------------


def finish(client: TestClient, task_id: int, **kwargs):
    return client.post(f"/api/tasks/{task_id}/finish", json={}, **kwargs)


def test_finishing_a_task_ends_its_claim(client: TestClient, trio) -> None:
    one, two, target = trio
    claim(client, target, one)

    assert finish(client, target, headers=session_of(one)).status_code == 200

    assert read(client, target)["claim"] is None
    with Session(client.app.state.engine) as db:
        assert not db.exec(select(TaskClaim)).all()


def test_an_agent_may_not_finish_a_task_another_session_claimed(client: TestClient, trio) -> None:
    one, two, target = trio
    claim(client, target, one)

    response = finish(client, target, headers=session_of(two))

    assert response.status_code == 409
    assert response.json()["reason"] == "task_claimed"
    assert f"T-{one}" in response.json()["message"]
    assert read(client, target)["column"] != "done"


def test_you_may_finish_a_task_another_session_claimed(client: TestClient, trio) -> None:
    one, _, target = trio
    claim(client, target, one)

    assert finish(client, target).status_code == 200
    assert read(client, target)["claim"] is None


def test_moving_a_task_to_done_ends_its_claim(client: TestClient, trio) -> None:
    one, _, target = trio
    claim(client, target, one)

    moved(client, target, "done")

    assert read(client, target)["claim"] is None


def test_deleting_a_task_drops_the_claims_on_it_and_by_its_session(
    client: TestClient, session_host: FakeSessionHost, trio
) -> None:
    one, two, target = trio
    claim(client, target, one)

    assert client.delete(f"/api/tasks/{one}", params={"stop_session": True}).status_code == 204

    with Session(client.app.state.engine) as db:
        assert not db.exec(select(TaskClaim)).all()


# --- what can be picked up -------------------------------------------------------------------


def ready(client: TestClient, project: dict) -> list[int]:
    response = client.get(f"/api/projects/{project['id']}/tasks", params={"ready": True})
    assert response.status_code == 200, response.text
    return [t["id"] for t in response.json()]


def test_ready_leaves_out_claimed_tasks_and_those_with_a_live_session(
    client: TestClient, project: dict, trio
) -> None:
    one, two, target = trio
    assert ready(client, project) == [target]

    claim(client, target, one)

    assert ready(client, project) == []


def test_a_lapsed_claim_makes_a_task_ready_again(
    client: TestClient, project: dict, session_host: FakeSessionHost, trio
) -> None:
    one, two, target = trio
    claim(client, target, one)
    session_host.stop(one)
    session_host.stop(two)

    assert ready(client, project) == [one, two, target]


def test_ready_leaves_out_a_task_with_an_unfinished_run(
    client: TestClient, project: dict, workflows: Path
) -> None:
    write_workflow(
        workflows,
        "go",
        f"version: 1\nprojects: [{project['name']}]\nsteps:\n  - id: ask\n    type: gate\n"
        "    message: Go?\n    answers: [go, no]\n",
    )
    task = make_task(client, project["id"], "with a run")["id"]
    other = make_task(client, project["id"], "free")["id"]
    assert ready(client, project) == [task, other]

    assert dispatch(client, task, "go").status_code == 201

    assert ready(client, project) == [other]


def test_ready_cannot_be_answered_while_the_sessions_cannot_be_queried(
    client: TestClient, project: dict, session_host: FakeSessionHost
) -> None:
    session_host.listing_failure = "tmux is down"

    response = client.get(f"/api/projects/{project['id']}/tasks", params={"ready": True})

    assert response.status_code == 502


# --- cdeck task claim ------------------------------------------------------------------------


def in_session(task_id: int) -> dict[str, str]:
    return {**DEFAULT_ENV, "CDECK_SESSION_TASK": str(task_id)}


def test_cdeck_task_claim_claims_for_its_session_and_releases(
    cdeck_cli: CdeckCli, client: TestClient, project: dict, trio
) -> None:
    one, two, target = trio
    cwd = project["working_dir"]

    done = cdeck_cli("claim", f"T-{target}", env=in_session(one), cwd=cwd)
    assert done.code == 0, done.err
    assert done.out.strip() == f"T-{target}: Claimed"
    assert (
        "Claimed by: the Session on T-" + str(one) in cdeck_cli("show", f"T-{target}", cwd=cwd).out
    )

    refused = cdeck_cli("claim", f"T-{target}", env=in_session(two), cwd=cwd)
    assert refused.code != 0
    assert f"T-{one}" in refused.err

    let_go = cdeck_cli("claim", f"T-{target}", "--release", env=in_session(one), cwd=cwd)
    assert let_go.code == 0, let_go.err
    assert read(client, target)["claim"] is None


def test_cdeck_task_claim_outside_a_session_says_why(
    cdeck_cli: CdeckCli, project: dict, trio
) -> None:
    result = cdeck_cli("claim", f"T-{trio[2]}", cwd=project["working_dir"])

    assert result.code != 0
    assert "does not run in one" in result.err
