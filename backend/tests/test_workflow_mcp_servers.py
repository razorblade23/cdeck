"""A Workflow file's `mcp_servers:` block: what validates, and what widens (ADR-0058)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_workflow_error_location import validate
from test_workflow_widening import asked, on_disk, save, written_unasked

pytestmark = pytest.mark.usefixtures("web_project")

HEAD = "version: 1\nprojects: [web]\n"
STEP = "steps:\n  - {id: build, type: agent, changes_files: false%s}\n"
KODI = "{command: [uv, run, kodi-mcp], env: {URL: 'http://x'}, grants: [net], tools: [status]}"
NET = "grants: {net: {domains: [a.example]}}\n"


def file(servers: str = "", names: str = "", grants: str = NET) -> str:
    block = f"mcp_servers:\n  kodi: {servers}\n" if servers else ""
    return HEAD + grants + block + STEP % (f", mcp_servers: {names}" if names else "")


def error_of(client: TestClient, workflows: Path, text: str) -> str:
    found = validate(client, workflows, text)
    assert found["error"], "expected an error"
    return found["error"]


def test_a_file_with_servers_and_a_step_naming_one_is_valid(
    client: TestClient, workflows: Path
) -> None:
    assert validate(client, workflows, file(KODI, "[kodi]"))["error"] is None


def test_a_server_may_hold_only_a_command(client: TestClient, workflows: Path) -> None:
    assert validate(client, workflows, file("{command: [a]}", "[kodi]"))["error"] is None


@pytest.mark.parametrize(
    "server",
    [
        "{}",
        "{env: {A: b}}",
        "{command: []}",
        "{command: 'uv run x'}",
        "{command: [1]}",
        "{command: [a], env: {A: 1}}",
        "{command: [a], env: [A]}",
        "{command: [a], grants: net}",
        "{command: [a], grants: [1]}",
        "{command: [a], tools: status}",
        "{command: [a], tools: [1]}",
        "{command: [a], shell: true}",
    ],
)
def test_a_malformed_server_is_refused(client: TestClient, workflows: Path, server: str) -> None:
    assert error_of(client, workflows, file(server))


def test_a_step_naming_an_unknown_server_is_refused_naming_both(
    client: TestClient, workflows: Path
) -> None:
    error = error_of(client, workflows, file(KODI, "[nope]"))

    assert "build" in error
    assert "nope" in error


def test_a_step_naming_a_server_with_no_block_is_refused(
    client: TestClient, workflows: Path
) -> None:
    assert "kodi" in error_of(client, workflows, file("", "[kodi]"))


def test_a_server_naming_an_undefined_grant_is_refused(client: TestClient, workflows: Path) -> None:
    error = error_of(client, workflows, file("{command: [a], grants: [nope]}"))

    assert "kodi" in error
    assert "nope" in error


@pytest.mark.parametrize("given", ["web_tools: true", "command_minutes: 5"])
def test_a_server_grant_with_web_tools_or_command_minutes_is_refused(
    client: TestClient, workflows: Path, given: str
) -> None:
    text = file("{command: [a], grants: [net]}", grants=f"grants: {{net: {{{given}}}}}\n")

    error = error_of(client, workflows, text)

    assert "kodi" in error
    assert "net" in error
    assert given.split(":")[0] in error


def test_a_server_grant_with_caches_is_refused(client: TestClient, workflows: Path) -> None:
    grants = "grants: {net: {caches: {CARGO_HOME: cargo}}}\n"

    error = error_of(client, workflows, file("{command: [a], grants: [net]}", grants=grants))

    assert "MCP server 'kodi': Grant 'net' gives the `caches` entry 'CARGO_HOME'" in error


def test_a_step_may_use_such_a_grant_that_no_server_does(
    client: TestClient, workflows: Path
) -> None:
    text = HEAD + "grants: {net: {web_tools: true}}\n" + STEP % ", grants: [net]"

    assert validate(client, workflows, text)["error"] is None


def test_a_server_grant_with_a_refused_read_path_is_refused_as_any_grant_is(
    client: TestClient, workflows: Path
) -> None:
    text = file("{command: [a], grants: [net]}", grants="grants: {net: {read: [~/.ssh]}}\n")

    found = validate(client, workflows, text)

    assert "Grant 'net' may not read '~/.ssh'" in found["error"]
    assert found["location"]["field"] == ["grants", "net", "read", 0]


# What widens.


def base(servers: str = KODI, names: str = "[kodi]", grants: str = "{net: {domains: [a]}}") -> str:
    return (
        "version: 1\nprojects: [web]\n"
        f"grants: {grants}\n"
        + (f"mcp_servers:\n  kodi: {servers}\n" if servers else "")
        + "steps:\n  - {id: build, type: agent"
        + (f", mcp_servers: {names}" if names else "")
        + "}\n"
    )


def test_a_new_server_is_a_widening(client: TestClient, workflows: Path) -> None:
    changes = asked(client, workflows, base("", ""), base(KODI, ""))

    assert changes == ["MCP server 'kodi' is added."]
    written_unasked(client, workflows, base("", ""), base(KODI, ""), confirm_widening=True)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("[uv, run, kodi-mcp]", "[uv, run, other]"),
        ("{URL: 'http://x'}", "{URL: 'http://y'}"),
        ("{URL: 'http://x'}", "{URL: 'http://x', B: c}"),
        ("grants: [net]", "grants: [net, more]"),
        ("tools: [status]", "tools: [status, rpc]"),
        ("tools: [status]", "tools: []"),
    ],
)
def test_changing_any_field_of_a_server_is_a_widening(
    client: TestClient, workflows: Path, old: str, new: str
) -> None:
    grants = "{net: {domains: [a]}, more: {}}"
    before = base(grants=grants)
    after = before.replace(old, new)
    assert after != before

    changes = asked(client, workflows, before, after)

    assert len(changes) == 1
    assert "MCP server 'kodi'" in changes[0]


def test_adding_a_field_to_a_server_is_a_widening(client: TestClient, workflows: Path) -> None:
    before = base("{command: [a]}")
    after = base("{command: [a], env: {A: b}}")

    assert len(asked(client, workflows, before, after)) == 1


def test_a_step_naming_a_server_it_did_not_is_a_widening(
    client: TestClient, workflows: Path
) -> None:
    changes = asked(client, workflows, base(names=""), base(names="[kodi]"))

    assert changes == ["Agent step 'build' now names the MCP server 'kodi'."]


def test_removing_a_server_or_a_name_is_not_a_widening(client: TestClient, workflows: Path) -> None:
    written_unasked(client, workflows, base(), base("", ""))
    written_unasked(client, workflows, base(), base(names=""))


def test_a_file_that_changes_none_of_these_is_not_a_widening(
    client: TestClient, workflows: Path
) -> None:
    before = base()
    path = on_disk(workflows, before)

    response = save(client, path, before.replace("projects: [web]", "projects: [web]\nname: x"))

    assert response.status_code == 200, response.text
