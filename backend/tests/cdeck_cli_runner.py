"""Runs `cdeck task` and `cdeck run` commands against the real app, as the one test seam of the
command: the same code a Session runs, with its HTTP calls handed to the app's own `TestClient`
instead of the network. The `cdeck_cli` fixture in `conftest.py` provides it.
"""

import io
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from cdeck.cli import main
from cdeck.cli.api import Reply

# Never the user's own cdeck: the transport answers whatever address it is given.
DEFAULT_ENV = {"CDECK_URL": "http://127.0.0.1:8420"}


@dataclass
class CliResult:
    code: int
    out: str
    err: str

    def json(self) -> Any:
        return json.loads(self.out)


class AppTransport:
    def __init__(self, client: TestClient) -> None:
        self._client = client

    def send(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str],
    ) -> Reply:
        response = self._client.request(method, url, json=json, params=params, headers=headers)
        try:
            body = response.json()
        except ValueError:
            body = None
        return Reply(response.status_code, body, response.text)


class CdeckCli:
    def __init__(self, client: TestClient, default_cwd: Path) -> None:
        self._transport = AppTransport(client)
        self._default_cwd = default_cwd

    def __call__(
        self,
        *argv: str,
        cwd: Path | str | None = None,
        stdin: str = "",
        env: Mapping[str, str] | None = None,
    ) -> CliResult:
        return self.group("task", *argv, cwd=cwd, stdin=stdin, env=env)

    def run(self, *argv: str, **more: Any) -> CliResult:
        """`cdeck run ...`; the arguments come after `run`."""
        return self.group("run", *argv, **more)

    def group(
        self,
        group: str,
        *argv: str,
        cwd: Path | str | None = None,
        stdin: str = "",
        env: Mapping[str, str] | None = None,
    ) -> CliResult:
        out, err = io.StringIO(), io.StringIO()
        try:
            code = main(
                [group, *argv],
                env=DEFAULT_ENV if env is None else env,
                cwd=str(cwd or self._default_cwd),
                stdin=io.StringIO(stdin),
                stdout=out,
                stderr=err,
                transport=self._transport,
            )
        except SystemExit as exit:  # argparse, for a command line it does not understand
            code = exit.code if isinstance(exit.code, int) else 1
        return CliResult(code, out.getvalue(), err.getvalue())
