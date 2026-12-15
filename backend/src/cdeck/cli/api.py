"""The HTTP API of cdeck, which is all the command ever talks to; it never opens the database.

Every request says it is an Agent's, whoever typed it (ADR-0036).
"""

from dataclasses import dataclass
from typing import Any, Protocol

from cdeck.cli.errors import CliError

AUTHOR_HEADER = {"X-Cdeck-Author": "agent"}
TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class Reply:
    status: int
    body: Any  # the parsed JSON; None if there was none


class Unreachable(Exception):
    """cdeck could not be spoken to at all."""


class Transport(Protocol):
    def send(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str],
    ) -> Reply:
        """Raises Unreachable if there was no answer."""
        ...


class RequestsTransport:
    """The real thing, over the network."""

    def send(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str],
    ) -> Reply:
        import requests  # only now, so that a command that never gets this far is quicker

        try:
            response = requests.request(
                method, url, json=json, params=params, headers=headers, timeout=TIMEOUT_SECONDS
            )
        except requests.RequestException as error:
            raise Unreachable(str(error)) from error
        try:
            body = response.json()
        except ValueError:
            body = None
        return Reply(response.status_code, body)


class Api:
    def __init__(self, base_url: str, transport: Transport) -> None:
        self._base_url = base_url
        self._transport = transport

    def get(self, path: str, **params: Any) -> Any:
        return self._call("GET", path, params=params)

    def post(self, path: str, json: Any = None) -> Any:
        return self._call("POST", path, json=json)

    def _call(
        self, method: str, path: str, *, json: Any = None, params: dict[str, Any] | None = None
    ) -> Any:
        try:
            reply = self._transport.send(
                method,
                f"{self._base_url}/api{path}",
                json=json,
                params=params or None,
                headers=AUTHOR_HEADER,
            )
        except Unreachable as error:
            raise CliError(
                f"cdeck is not answering at {self._base_url}. Start it with `cdeck`, "
                "or set CDECK_URL to where it runs."
            ) from error
        if reply.status >= 400:
            raise CliError(_what_went_wrong(reply))
        return reply.body


def _what_went_wrong(reply: Reply) -> str:
    body = reply.body
    if isinstance(body, dict):
        if isinstance(body.get("message"), str):
            return body["message"]
        detail = body.get("detail")
        if isinstance(detail, str):
            return detail
        if isinstance(detail, list):  # FastAPI's validation errors
            return "; ".join(
                str(d.get("msg", d)) if isinstance(d, dict) else str(d) for d in detail
            )
    return f"cdeck answered {reply.status}, which the command does not understand."
