"""The setting for the offer of Continue fresh, over HTTP."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from cdeck.board.models import AppSetting
from cdeck.config import Settings
from cdeck.main import create_app

PATH = "/api/continue-fresh-offer"
AGENT = {"X-Cdeck-Author": "agent"}


def offer(client: TestClient) -> dict:
    response = client.get(PATH)
    assert response.status_code == 200, response.text
    return response.json()


def put(client: TestClient, part: str, value: object, **kwargs):
    return client.put(f"{PATH}/{part}", json={part: value}, **kwargs)


def test_it_is_shown_at_70_until_changed(client: TestClient) -> None:
    assert offer(client) == {"shown": True, "percentage": 70}


def test_each_part_is_set_by_itself(client: TestClient) -> None:
    assert put(client, "percentage", 55).status_code == 204
    assert offer(client) == {"shown": True, "percentage": 55}

    assert put(client, "shown", False).status_code == 204
    assert offer(client) == {"shown": False, "percentage": 55}

    assert put(client, "shown", True).status_code == 204
    assert put(client, "percentage", 90).status_code == 204
    assert offer(client) == {"shown": True, "percentage": 90}


@pytest.mark.parametrize("percentage", [1, 100])
def test_the_bounds_are_taken(client: TestClient, percentage: int) -> None:
    assert put(client, "percentage", percentage).status_code == 204
    assert offer(client)["percentage"] == percentage


@pytest.mark.parametrize("percentage", [0, 101, -5, 70.5, 70.0, "70", "", True, None, [70]])
def test_anything_but_a_whole_number_from_1_to_100_is_refused(
    client: TestClient, percentage: object
) -> None:
    put(client, "percentage", 40)

    refused = put(client, "percentage", percentage)

    assert refused.status_code == 422, refused.text
    assert refused.json()["reason"] == "percentage_invalid"
    assert offer(client)["percentage"] == 40


@pytest.mark.parametrize("shown", ["no", 0, None])
def test_the_switch_takes_only_true_or_false(client: TestClient, shown: object) -> None:
    assert put(client, "shown", shown).status_code == 422
    assert offer(client)["shown"] is True


@pytest.mark.parametrize(("part", "value"), [("shown", False), ("percentage", 30)])
def test_an_agent_may_read_it_but_not_change_it(
    client: TestClient, part: str, value: object
) -> None:
    refused = put(client, part, value, headers=AGENT)

    assert (refused.status_code, refused.json()["reason"]) == (403, "agent_forbidden")
    assert client.get(PATH, headers=AGENT).json() == {"shown": True, "percentage": 70}


@pytest.mark.parametrize("stored", ["", "lots", "70.5", "0", "101", None])
def test_a_stored_value_that_cant_be_read_is_the_default(
    client: TestClient, stored: str | None
) -> None:
    with Session(client.app.state.engine) as session:
        session.add(AppSetting(key="continue_fresh_offer_percentage", value=stored))
        session.add(AppSetting(key="continue_fresh_offer_shown", value=stored))
        session.commit()

    assert offer(client) == {"shown": True, "percentage": 70}


def test_it_is_kept_across_a_restart(client: TestClient, database_file: Path, tmp_path) -> None:
    put(client, "shown", False)
    put(client, "percentage", 42)

    settings = Settings(database_url=f"sqlite:///{database_file}", frontend_dist=tmp_path / "none")
    with TestClient(create_app(settings)) as restarted:
        assert offer(restarted) == {"shown": False, "percentage": 42}
