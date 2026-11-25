"""Which requests cdeck answers at all, judged by their Host and Origin headers.

cdeck has no login, so this is what keeps other websites open in the browser away from it, by
cross-site requests and by DNS rebinding. It stands in front of the whole app: the HTTP API,
static files and WebSockets.
"""

import re
from collections.abc import Iterable
from typing import NamedTuple

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
DEFAULT_PORTS = {"http": 80, "https": 443}
WEBSOCKET_POLICY_VIOLATION = 1008

# A host name or bracketed IPv6 address, then maybe a port, and nothing else.
AUTHORITY = re.compile(r"(?:\[([0-9a-f:.]+)\]|([a-z0-9_.-]+))(?::([0-9]{1,5}))?")


class Authority(NamedTuple):
    host: str
    port: int | None


def parse_authority(value: str) -> Authority | None:
    """The host, lower case and without brackets, and the port of a `host[:port]`."""
    match = AUTHORITY.fullmatch(value.lower())
    if match is None:
        return None
    ipv6, name, port = match.groups()
    return Authority(ipv6 or name, None if port is None else int(port))


def is_origin_of(origin: str, host: Authority) -> bool:
    """Whether the origin is a web page's, served by this host name and port.

    The schemes are not compared: behind an HTTPS proxy such as `tailscale serve`, cdeck itself
    is spoken to in plain HTTP. A port left out stands for the default of the origin's scheme.
    """
    scheme, _, rest = origin.partition("://")
    authority = parse_authority(rest)
    default = DEFAULT_PORTS.get(scheme.lower())
    if authority is None or default is None:
        return False

    def explicit(port: int | None) -> int:
        return default if port is None else port

    return authority.host == host.host and explicit(authority.port) == explicit(host.port)


class AccessMiddleware:
    """Refuse a request unless its Host is allowed and its Origin, if any, is for that host."""

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str] = ()) -> None:
        self.app = app
        added = (host.strip().strip("[]").lower() for host in allowed_hosts)
        self.allowed_hosts = frozenset(LOCAL_HOSTS) | frozenset(filter(None, added))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            refusal = self._refusal(Headers(scope=scope))
            if refusal is not None:
                if scope["type"] == "websocket":
                    response = WebSocketClose(code=WEBSOCKET_POLICY_VIOLATION)
                else:
                    reason, message = refusal
                    response = JSONResponse({"reason": reason, "message": message}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def _refusal(self, headers: Headers) -> tuple[str, str] | None:
        """Why the request is refused, as a reason and a message, or None if it may pass."""
        hosts = headers.getlist("host")
        host = parse_authority(hosts[0]) if len(hosts) == 1 else None
        if host is None or host.host not in self.allowed_hosts:
            return (
                "host_not_allowed",
                "cdeck does not answer for this host name. "
                "Add it to CDECK_ALLOWED_HOSTS to allow it.",
            )
        origins = headers.getlist("origin")
        if origins and (len(origins) > 1 or not is_origin_of(origins[0], host)):
            return ("origin_not_allowed", "cdeck does not answer pages from another origin.")
        return None
