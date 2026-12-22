"""The MCP servers a step names, as the request of its Attempt carries them (ADR-0058)."""

from typing import Any

# What a server's Grants may give it: `web_tools`, `command_minutes` and `caches` mean nothing to
# a server.
REACH_KEYS = ("domains", "read")


def servers_of(document: dict[str, Any], names: list[str]) -> list[dict[str, Any]]:
    """The servers of the file that the step names, each with its Grants merged into one reach
    (`domains`, `read`, `unix_sockets`). A name the file doesn't hold is left out: validation
    refused such a file already.
    """
    held = document.get("mcp_servers") or {}
    grants = document.get("grants") or {}
    servers = []
    for name in names:
        block = held.get(name)
        if block is None:
            continue
        reach: dict[str, Any] = {"domains": [], "read": [], "unix_sockets": False}
        for grant_name in block.get("grants", []):
            grant = grants.get(grant_name, {})
            for key in REACH_KEYS:
                reach[key] += [i for i in grant.get(key, []) if i not in reach[key]]
            reach["unix_sockets"] = reach["unix_sockets"] or bool(grant.get("unix_sockets"))
        servers.append(
            {
                "name": name,
                "command": list(block["command"]),
                "env": dict(block.get("env") or {}),
                "grants": reach,
                "tools": block.get("tools"),
            }
        )
    return servers


def request_servers(run: Any, step: dict[str, Any], has_tools: bool) -> dict[str, Any]:
    """The `mcp_servers` of the request: only a step that names some and has tools has it."""
    if not has_tools:
        return {}
    servers = servers_of(step.get("grants_document") or run.workflow, step.get("mcp_servers", []))
    return {"mcp_servers": servers} if servers else {}
