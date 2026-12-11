from fastapi.testclient import TestClient
from sqlmodel import Session

from cdeck.board import default_model

CLAUDE_CODE = {
    "agent": "Claude Code",
    "models": [
        {"id": "opus", "label": "Opus"},
        {"id": "sonnet", "label": "Sonnet"},
        {"id": "haiku", "label": "Haiku"},
    ],
}


def test_the_models_are_listed_with_no_default_model_at_first(client: TestClient) -> None:
    response = client.get("/api/models")

    assert response.status_code == 200
    assert response.json() == {"default_model": None, "agents": [CLAUDE_CODE]}


def test_a_default_model_that_is_set_is_listed(client: TestClient) -> None:
    assert client.put("/api/default-model", json={"model": "sonnet"}).status_code == 204

    assert client.get("/api/models").json()["default_model"] == "sonnet"


def test_a_default_model_may_be_changed(client: TestClient) -> None:
    client.put("/api/default-model", json={"model": "sonnet"})
    client.put("/api/default-model", json={"model": "haiku"})

    assert client.get("/api/models").json()["default_model"] == "haiku"


def test_a_default_model_may_be_cleared(client: TestClient) -> None:
    client.put("/api/default-model", json={"model": "opus"})

    assert client.put("/api/default-model", json={"model": None}).status_code == 204

    assert client.get("/api/models").json()["default_model"] is None


def test_an_unknown_model_is_refused_and_changes_nothing(client: TestClient) -> None:
    client.put("/api/default-model", json={"model": "opus"})

    response = client.put("/api/default-model", json={"model": "gpt-9"})

    assert response.status_code == 422
    assert response.json()["reason"] == "unknown_model"
    assert client.get("/api/models").json()["default_model"] == "opus"


def test_a_model_is_required_in_the_body(client: TestClient) -> None:
    assert client.put("/api/default-model", json={}).status_code == 422


def test_resolve_gives_the_model_chosen(client: TestClient) -> None:
    client.put("/api/default-model", json={"model": "opus"})

    with Session(client.app.state.engine) as session:
        assert default_model.resolve(session, "haiku") == "haiku"


def test_resolve_gives_the_default_model_when_none_is_chosen(client: TestClient) -> None:
    client.put("/api/default-model", json={"model": "opus"})

    with Session(client.app.state.engine) as session:
        assert default_model.resolve(session, None) == "opus"


def test_resolve_gives_none_with_no_choice_and_no_default_model(client: TestClient) -> None:
    with Session(client.app.state.engine) as session:
        assert default_model.resolve(session, None) is None
