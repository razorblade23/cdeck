from fake_launcher import FakeLauncher
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlmodel import Session

from cdeck.agents.codex.launching import CodexLauncher
from cdeck.agents.launcher import ModelChoice
from cdeck.agents.registry import CLAUDE_CODE, CODEX, codex_agent
from cdeck.board import default_model
from cdeck.board.models import AppSetting
from cdeck.config import Settings

CLAUDE_CODE_MODELS = {
    "key": CLAUDE_CODE,
    "agent": "Claude Code",
    "models": [
        {"id": "opus", "label": "Opus"},
        {"id": "sonnet", "label": "Sonnet"},
        {"id": "haiku", "label": "Haiku"},
    ],
    "default_model": None,
}


def test_the_models_are_listed_with_no_default_model_at_first(client: TestClient) -> None:
    response = client.get("/api/models")

    assert response.status_code == 200
    assert response.json() == {"agents": [CLAUDE_CODE_MODELS]}


def test_a_default_model_that_is_set_is_listed(client: TestClient) -> None:
    assert (
        client.put(
            "/api/default-model", json={"agent": "claude-code", "model": "sonnet"}
        ).status_code
        == 204
    )

    assert defaults(client)[CLAUDE_CODE] == "sonnet"


def test_a_default_model_may_be_changed(client: TestClient) -> None:
    client.put("/api/default-model", json={"agent": "claude-code", "model": "sonnet"})
    client.put("/api/default-model", json={"agent": "claude-code", "model": "haiku"})

    assert defaults(client)[CLAUDE_CODE] == "haiku"


def test_a_default_model_may_be_cleared(client: TestClient) -> None:
    client.put("/api/default-model", json={"agent": "claude-code", "model": "opus"})

    assert (
        client.put("/api/default-model", json={"agent": "claude-code", "model": None}).status_code
        == 204
    )

    assert defaults(client)[CLAUDE_CODE] is None


def test_an_unknown_model_is_refused_and_changes_nothing(client: TestClient) -> None:
    client.put("/api/default-model", json={"agent": "claude-code", "model": "opus"})

    response = client.put("/api/default-model", json={"agent": "claude-code", "model": "gpt-9"})

    assert response.status_code == 422
    assert response.json()["reason"] == "unknown_model"
    assert defaults(client)[CLAUDE_CODE] == "opus"


def test_a_model_is_required_in_the_body(client: TestClient) -> None:
    assert client.put("/api/default-model", json={}).status_code == 422


def test_resolve_gives_the_model_chosen(client: TestClient) -> None:
    client.put("/api/default-model", json={"agent": "claude-code", "model": "opus"})

    with Session(client.app.state.engine) as session:
        assert default_model.resolve(session, CLAUDE_CODE, None, "haiku") == "haiku"


def test_resolve_gives_the_default_model_when_none_is_chosen(client: TestClient) -> None:
    client.put("/api/default-model", json={"agent": "claude-code", "model": "opus"})

    with Session(client.app.state.engine) as session:
        assert default_model.resolve(session, CLAUDE_CODE, None, None) == "opus"


def test_resolve_gives_none_with_no_choice_and_no_default_model(client: TestClient) -> None:
    with Session(client.app.state.engine) as session:
        assert default_model.resolve(session, CLAUDE_CODE, None, None) is None


# Each Agent has its own Default model (ADR-0033)


class CodexOffering(FakeLauncher):
    """A Codex launcher that offers models of its own."""

    models = (ModelChoice("gpt-x", "GPT X"), ModelChoice("gpt-y", "GPT Y"))


def install_codex(client: TestClient, launcher: object | None = None) -> None:
    client.app.state.agents[CODEX] = codex_agent(
        Settings(), installed=True, launcher=launcher or CodexOffering()
    )


def put_default(client: TestClient, agent: str, model: str | None) -> Response:
    return client.put("/api/default-model", json={"agent": agent, "model": model})


def defaults(client: TestClient) -> dict[str, str | None]:
    return {a["key"]: a["default_model"] for a in client.get("/api/models").json()["agents"]}


def test_every_installed_agent_is_listed_with_its_models_and_default_model(
    client: TestClient,
) -> None:
    install_codex(client)
    put_default(client, CLAUDE_CODE, "opus")

    agents = client.get("/api/models").json()["agents"]

    assert [a["key"] for a in agents] == [CLAUDE_CODE, CODEX]
    assert agents[1]["agent"] == "Codex"
    assert agents[1]["models"] == [
        {"id": "gpt-x", "label": "GPT X"},
        {"id": "gpt-y", "label": "GPT Y"},
    ]
    assert defaults(client) == {CLAUDE_CODE: "opus", CODEX: None}


def test_an_agent_that_is_not_installed_is_not_listed(client: TestClient) -> None:
    assert [a["key"] for a in client.get("/api/models").json()["agents"]] == [CLAUDE_CODE]


def test_a_default_model_is_stored_for_its_agent_only(client: TestClient) -> None:
    install_codex(client)

    assert put_default(client, CODEX, "gpt-x").status_code == 204
    assert defaults(client) == {CLAUDE_CODE: None, CODEX: "gpt-x"}

    put_default(client, CLAUDE_CODE, "haiku")
    put_default(client, CODEX, None)
    assert defaults(client) == {CLAUDE_CODE: "haiku", CODEX: None}


def test_a_model_of_another_agent_is_refused_for_this_one(client: TestClient) -> None:
    install_codex(client)
    put_default(client, CLAUDE_CODE, "opus")

    for agent, model in ((CODEX, "opus"), (CLAUDE_CODE, "gpt-x")):
        response = put_default(client, agent, model)
        assert response.status_code == 422
        assert response.json()["reason"] == "unknown_model"
    assert defaults(client) == {CLAUDE_CODE: "opus", CODEX: None}


def test_an_agent_with_no_models_can_have_none_set_but_can_be_unset(client: TestClient) -> None:
    install_codex(client, CodexLauncher(codex_command="no-such-codex-program"))

    refused = put_default(client, CODEX, "gpt-x")

    assert (refused.status_code, refused.json()["reason"]) == (422, "unknown_model")
    assert put_default(client, CODEX, None).status_code == 204
    assert [a["models"] for a in client.get("/api/models").json()["agents"]][1] == []


def test_an_unknown_or_uninstalled_agent_is_refused(client: TestClient) -> None:
    assert put_default(client, "nope", None).status_code == 422
    assert put_default(client, CODEX, None).status_code == 409  # not installed in this app


def test_an_agent_is_required_in_the_body(client: TestClient) -> None:
    assert client.put("/api/default-model", json={"model": "opus"}).status_code == 422


def set_stored(client: TestClient, key: str, value: str) -> None:
    with Session(client.app.state.engine) as session:
        session.add(AppSetting(key=key, value=value))
        session.commit()


def test_an_existing_default_model_setting_is_claude_codes(client: TestClient) -> None:
    install_codex(client)
    set_stored(client, "default_model", "sonnet")

    assert defaults(client) == {CLAUDE_CODE: "sonnet", CODEX: None}


def test_resolve_never_gives_another_agents_default_model(client: TestClient) -> None:
    install_codex(client)
    put_default(client, CLAUDE_CODE, "opus")
    put_default(client, CODEX, "gpt-x")
    agents = client.app.state.agents

    with Session(client.app.state.engine) as session:
        claude = agents[CLAUDE_CODE].launcher
        codex = agents[CODEX].launcher
        assert default_model.resolve(session, CLAUDE_CODE, claude, None) == "opus"
        assert default_model.resolve(session, CODEX, codex, None) == "gpt-x"


def test_a_default_model_no_longer_offered_is_listed_but_resolves_to_none(
    client: TestClient,
) -> None:
    set_stored(client, "default_model", "retired")

    assert defaults(client)[CLAUDE_CODE] == "retired"
    with Session(client.app.state.engine) as session:
        launcher = client.app.state.agents[CLAUDE_CODE].launcher
        assert default_model.resolve(session, CLAUDE_CODE, launcher, None) is None
        assert default_model.get_default_model(session, CLAUDE_CODE) == "retired"  # kept
        assert default_model.resolve(session, CLAUDE_CODE, launcher, "haiku") == "haiku"
