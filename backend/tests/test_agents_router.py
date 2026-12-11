from fastapi.testclient import TestClient


def test_the_agents_are_listed_with_what_the_front_end_needs_to_name_and_drive_them(
    client: TestClient,
) -> None:
    response = client.get("/api/agents")

    assert response.status_code == 200
    body = response.json()
    assert body["default"] == "claude-code"
    agent = next(a for a in body["agents"] if a["key"] == "claude-code")
    assert agent["key"] == "claude-code"
    assert agent["display_name"] == "Claude Code"
    assert agent["newline_keys"] == ["Escape", "Enter"]
    assert agent["skill_prefix"] == "/"
    assert isinstance(agent["installed"], bool)
