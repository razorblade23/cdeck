"""The Kinds you add in Settings (ADR-0061): the list, the built-in two, the name rules, who may
change them, and when a Kind can be removed.
"""

import pytest
from fastapi.testclient import TestClient

from cdeck.board import kinds

AGENT = {"X-Cdeck-Author": "agent"}


def add(client: TestClient, name: str, **kw):
    body = {"name": name, "description": kw.get("description", f"For {name}.")}
    return client.post("/api/kinds", json=body, headers=kw.get("headers"))


def names(client: TestClient) -> list[str]:
    return [k["name"] for k in client.get("/api/kinds").json()]


def test_there_are_two_built_in_kinds_at_first(client: TestClient) -> None:
    listed = client.get("/api/kinds").json()

    assert [(k["name"], k["built_in"]) for k in listed] == [("technical", True), ("human", True)]
    assert all(k["description"] for k in listed)


def test_an_added_kind_follows_the_built_in_ones_in_the_order_added(client: TestClient) -> None:
    assert add(client, "research").status_code == 201
    assert add(client, "design").status_code == 201

    assert names(client) == ["technical", "human", "research", "design"]


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("human", "kind_name_taken"),
        ("triage", "kind_name_invalid"),
        ("untriaged", "kind_name_invalid"),
        ("9lives", "kind_name_invalid"),
        ("has space", "kind_name_invalid"),
        ("x" * 25, "kind_name_invalid"),
    ],
)
def test_a_name_that_is_taken_or_not_allowed_is_refused(
    client: TestClient, name: str, reason: str
) -> None:
    response = add(client, name)

    assert (response.status_code, response.json()["reason"]) == (422, reason)


def test_a_name_of_the_longest_length_is_accepted_and_turned_lowercase(client: TestClient) -> None:
    assert add(client, "Design").json()["name"] == "design"
    assert add(client, "a" * 24).status_code == 201


@pytest.mark.parametrize(
    ("description", "reason"),
    [(" ", "kind_description_empty"), ("x" * 301, "kind_description_too_long")],
)
def test_a_description_that_is_empty_or_too_long_is_refused(
    client: TestClient, description: str, reason: str
) -> None:
    response = add(client, "design", description=description)

    assert (response.status_code, response.json()["reason"]) == (422, reason)


def test_a_built_in_kind_may_change_its_description_but_not_be_removed(client: TestClient) -> None:
    changed = client.put("/api/kinds/technical", json={"description": "A  brief\nfirst."})
    removed = client.delete("/api/kinds/human")

    assert changed.json()["description"] == "A brief first."
    assert client.get("/api/kinds").json()[0]["description"] == "A brief first."
    assert (removed.status_code, removed.json()["reason"]) == (409, "kind_built_in")
    assert names(client) == ["technical", "human"]


def test_an_added_kind_may_change_its_description_and_be_removed(client: TestClient) -> None:
    add(client, "design")

    edited = client.put("/api/kinds/design", json={"description": "Looks."})
    removed = client.delete("/api/kinds/design")

    assert edited.json() == {"name": "design", "description": "Looks.", "built_in": False}
    assert removed.status_code == 204
    assert names(client) == ["technical", "human"]


def test_a_kind_that_is_not_there_is_not_found(client: TestClient) -> None:
    edited = client.put("/api/kinds/nope", json={"description": "x"})
    removed = client.delete("/api/kinds/nope")

    assert (edited.status_code, edited.json()["reason"]) == (404, "kind_not_found")
    assert (removed.status_code, removed.json()["reason"]) == (404, "kind_not_found")


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        ("POST", "/api/kinds", {"name": "x", "description": "y"}),
        ("PUT", "/api/kinds/technical", {"description": "y"}),
        ("DELETE", "/api/kinds/technical", None),
    ],
)
def test_an_agent_may_not_change_the_kinds(
    client: TestClient, method: str, url: str, body: dict | None
) -> None:
    response = client.request(method, url, json=body, headers=AGENT)

    assert (response.status_code, response.json()["reason"]) == (403, "agent_forbidden")


def test_removal_is_refused_while_something_uses_the_kind_and_names_up_to_three(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(client, "design")
    monkeypatch.setattr(kinds, "users_of", lambda session, part, name: ["T-1", "T-2", "T-3", "T-4"])

    response = client.delete("/api/kinds/design")

    assert (response.status_code, response.json()["reason"]) == (409, "kind_in_use")
    assert "T-1, T-2, T-3 and 1 more" in response.json()["message"]
    assert "design" in names(client)
