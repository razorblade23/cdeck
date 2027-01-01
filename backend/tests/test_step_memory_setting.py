"""The setting for the memory limit of each step, over HTTP."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from cdeck.agents import step_scope
from cdeck.board import step_memory
from cdeck.board.models import AppSetting
from cdeck.config import Settings
from cdeck.main import create_app

PATH = "/api/step-memory"
AGENT = {"X-Cdeck-Author": "agent"}
DEFAULT = {"limited": True, "gigabytes": 8, "problem": None}


@pytest.fixture(autouse=True)
def no_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    """Asking the real one starts a process, and its answer depends on the machine."""
    monkeypatch.setattr(step_scope, "problem", lambda: None)


def setting(client: TestClient) -> dict:
    response = client.get(PATH)
    assert response.status_code == 200, response.text
    return response.json()


def put(client: TestClient, part: str, value: object, **kwargs):
    return client.put(f"{PATH}/{part}", json={part: value}, **kwargs)


def limit_bytes(client: TestClient) -> int | None:
    with Session(client.app.state.engine) as session:
        return step_memory.limit_bytes(session)


def test_it_is_limited_to_8_gb_until_changed(client: TestClient) -> None:
    assert setting(client) == DEFAULT
    assert limit_bytes(client) == 8 * 1024**3


def test_each_part_is_set_by_itself(client: TestClient) -> None:
    assert put(client, "gigabytes", 12).status_code == 204
    assert setting(client) == DEFAULT | {"gigabytes": 12}
    assert limit_bytes(client) == 12 * 1024**3

    assert put(client, "limited", False).status_code == 204
    assert setting(client) == DEFAULT | {"limited": False, "gigabytes": 12}
    assert limit_bytes(client) is None

    assert put(client, "limited", True).status_code == 204
    assert limit_bytes(client) == 12 * 1024**3


def test_why_no_limit_can_be_put_on_steps_is_passed_on(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(step_scope, "problem", lambda: "No systemd here.")

    assert setting(client) == DEFAULT | {"problem": "No systemd here."}


@pytest.mark.parametrize("gigabytes", [1, 1024])
def test_the_bounds_are_taken(client: TestClient, gigabytes: int) -> None:
    assert put(client, "gigabytes", gigabytes).status_code == 204
    assert setting(client)["gigabytes"] == gigabytes


@pytest.mark.parametrize("gigabytes", [0, 1025, -5, 7.5, 8.0, "8", "", True, None, [8]])
def test_anything_but_a_whole_number_from_1_to_1024_is_refused(
    client: TestClient, gigabytes: object
) -> None:
    put(client, "gigabytes", 4)

    refused = put(client, "gigabytes", gigabytes)

    assert refused.status_code == 422, refused.text
    assert refused.json()["reason"] == "gigabytes_invalid"
    assert setting(client)["gigabytes"] == 4


@pytest.mark.parametrize("limited", ["no", 0, None])
def test_the_switch_takes_only_true_or_false(client: TestClient, limited: object) -> None:
    assert put(client, "limited", limited).status_code == 422
    assert setting(client)["limited"] is True


@pytest.mark.parametrize(("part", "value"), [("limited", False), ("gigabytes", 30)])
def test_an_agent_may_read_it_but_not_change_it(
    client: TestClient, part: str, value: object
) -> None:
    refused = put(client, part, value, headers=AGENT)

    assert (refused.status_code, refused.json()["reason"]) == (403, "agent_forbidden")
    assert client.get(PATH, headers=AGENT).json() == DEFAULT


@pytest.mark.parametrize("stored", ["", "lots", "7.5", "0", "1025", None])
def test_a_stored_value_that_cant_be_read_is_the_default(
    client: TestClient, stored: str | None
) -> None:
    with Session(client.app.state.engine) as session:
        session.add(AppSetting(key="step_memory_gigabytes", value=stored))
        session.add(AppSetting(key="step_memory_limited", value=stored))
        session.commit()

    assert setting(client) == DEFAULT


def test_it_is_kept_across_a_restart(client: TestClient, database_file: Path, tmp_path) -> None:
    put(client, "limited", False)
    put(client, "gigabytes", 42)

    settings = Settings(database_url=f"sqlite:///{database_file}", frontend_dist=tmp_path / "none")
    with TestClient(create_app(settings)) as restarted:
        assert setting(restarted) == DEFAULT | {"limited": False, "gigabytes": 42}
