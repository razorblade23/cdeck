"""The HTTP API of cdeck, which is all the command ever talks to; it never opens the database.

Every request says it is an Agent's, whoever typed it (ADR-0036).
"""

import errno
from dataclasses import dataclass
from typing import Any, Protocol

from cdeck.cli.errors import CliError

AUTHOR_HEADER = {"X-Cdeck-Author": "agent"}
SESSION_HEADER = "X-Cdeck-Session"
SANDBOX_RULES = (
    'prefix_rule(pattern = ["cdeck", "task"], decision = "allow")',
    'prefix_rule(pattern = ["cdeck", "run"], decision = "allow")',
    'prefix_rule(pattern = ["cdeck", "workflow"], decision = "allow")',
    'prefix_rule(pattern = ["cdeck", "project"], decision = "allow")',
)
TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class Reply:
    status: int
    body: Any  # the parsed JSON; None if there was none
    text: str = ""  # the body as text


class Unreachable(Exception):
    """cdeck could not be spoken to at all. `blocked` is set when the system refused the
    connection (a sandbox, say), as opposed to nobody listening.
    """

    def __init__(self, message: str = "", *, blocked: bool = False) -> None:
        super().__init__(message)
        self.blocked = blocked


def _is_refusal(error: BaseException | None) -> bool:
    """Whether the system refused a connection, anywhere in the chain of what caused `error`."""
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, PermissionError) or (
            isinstance(error, OSError) and error.errno in (errno.EPERM, errno.EACCES)
        ):
            return True
        error = error.__cause__ or error.__context__
    return False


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
            raise Unreachable(str(error), blocked=_is_refusal(error)) from error
        try:
            body = response.json()
        except ValueError:
            body = None
        return Reply(response.status_code, body, response.text)


class Api:
    def __init__(
        self, base_url: str, transport: Transport, session_task: str | None = None
    ) -> None:
        self._base_url = base_url
        self._transport = transport
        # The Task whose Session runs the command, if one does.
        self._headers = {
            **AUTHOR_HEADER,
            **({SESSION_HEADER: session_task} if session_task else {}),
        }

    def get(self, path: str, **params: Any) -> Any:
        return self._call("GET", path, params=params)

    def get_text(self, path: str) -> str:
        """A reply that is text, not JSON."""
        return self._call("GET", path, as_text=True)

    def post(self, path: str, json: Any = None) -> Any:
        return self._call("POST", path, json=json)

    def put(self, path: str, json: Any = None) -> Any:
        return self._call("PUT", path, json=json)

    def patch(self, path: str, json: Any = None) -> Any:
        return self._call("PATCH", path, json=json)

    def delete(self, path: str, **params: Any) -> Any:
        return self._call("DELETE", path, params=params)

    def _call(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        as_text: bool = False,
    ) -> Any:
        try:
            reply = self._transport.send(
                method,
                f"{self._base_url}/api{path}",
                json=json,
                params=params or None,
                headers=self._headers,
            )
        except Unreachable as error:
            if error.blocked:
                rules = " ".join(SANDBOX_RULES)
                raise CliError(
                    f"The sandbox blocks this command from reaching cdeck at {self._base_url}; "
                    "cdeck is probably running. Allow it outside the sandbox. For Codex, put "
                    f"these rules in `.codex/rules/cdeck.rules` of the project: {rules}. "
                    "For Claude Code, allow `Bash(cdeck task *)`, `Bash(cdeck run *)`, "
                    "`Bash(cdeck workflow *)` and `Bash(cdeck project *)`."
                ) from error
            raise CliError(
                f"cdeck is not answering at {self._base_url}. Start it with `cdeck`, "
                "or set CDECK_URL to where it runs."
            ) from error
        if reply.status >= 400:
            raise CliError(_what_went_wrong(reply))
        return reply.text if as_text else reply.body


def _field_error(error: dict) -> str:
    """One of FastAPI's validation errors, with the field it is about: `tracks.1.area: ...`."""
    message = str(error.get("msg", error))
    place = list(error.get("loc") or ())
    if place[:1] in (["body"], ["query"], ["path"], ["header"]):
        place = place[1:]
    return f"{'.'.join(map(str, place))}: {message}" if place else message


def _what_went_wrong(reply: Reply) -> str:
    body = reply.body
    if isinstance(body, dict):
        if isinstance(body.get("message"), str):
            return body["message"]
        detail = body.get("detail")
        if isinstance(detail, str):
            return detail
        if isinstance(detail, list):  # FastAPI's validation errors
            return "; ".join(_field_error(d) if isinstance(d, dict) else str(d) for d in detail)
    return f"cdeck answered {reply.status}, which the command does not understand."
