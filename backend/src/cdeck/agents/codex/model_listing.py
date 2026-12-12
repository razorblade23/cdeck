"""The Codex adapter's model listing: a one-shot `codex app-server` that lists the models Codex
offers, by `model/list` (ADR-0033).

It speaks the same JSON-RPC as the skill listing: `initialize`, the `initialized` notification,
then `model/list` for the visible models, again with the `cursor` of each page until a response
has no `nextCursor`. No thread is started and no prompt sent, so no model is asked.
"""

import os
import queue
import shutil
import subprocess
import time
from collections import deque
from threading import Event

from cdeck.agents.codex import skill_listing as rpc
from cdeck.agents.launcher import ModelChoice
from cdeck.data_dir import data_directory
from cdeck.session_errors import SessionHostError

TIMEOUT_SECONDS = 10.0
MAX_PAGES = 20  # of models, so that a Codex that never ends its pages can't hold the listing


def list_models(
    codex_command: str = "codex", *, timeout_seconds: float = TIMEOUT_SECONDS
) -> tuple[ModelChoice, ...]:
    """The visible models of the `codex_command`, in its order, each id once.

    Raises SessionHostError if Codex isn't installed, can't be run, is logged out, doesn't answer
    in time or answers in a form that isn't understood.
    """
    codex = shutil.which(codex_command)
    if codex is None:
        raise SessionHostError(f"{codex_command} is not installed or not on cdeck's PATH.")
    directory = os.path.join(data_directory(), "global-skills")  # one where no Project's config is
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        process = subprocess.Popen(
            [os.path.abspath(codex), *rpc.ARGUMENTS],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=directory,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError as error:
        raise SessionHostError(f"Could not run Codex: {error}") from error
    assert process.stdin is not None and process.stdout is not None
    assert process.stderr is not None
    lines: queue.Queue[object] = queue.Queue()
    printed: deque[str] = deque(maxlen=20)
    rpc._start(rpc._read_lines, process.stdout, lines)
    rpc._start(rpc._read_errors, process.stderr, printed)
    deadline = time.monotonic() + timeout_seconds
    stop = Event()

    def ask(request_id: int, method: str | None, params: dict) -> dict:
        if method is not None:
            rpc._send(process, {"id": request_id, "method": method, "params": params})
        answer = rpc._answer(process, lines, request_id, deadline, timeout_seconds, stop, printed)
        if "error" in answer:
            error = answer["error"]
            why = error.get("message") if isinstance(error, dict) else error
            why = " ".join(str(why or "it gave no reason").split())[: rpc.MAX_ERROR_CHARACTERS]
            raise SessionHostError(f"Codex could not list its models: {why}")
        return answer

    try:
        ask(rpc.INITIALIZE_ID, "initialize", rpc._CLIENT)
        rpc._send(process, {"method": "initialized"})
        models: dict[str, ModelChoice] = {}
        cursor = None
        for page in range(MAX_PAGES):
            params: dict = {"includeHidden": False}
            if cursor is not None:
                params["cursor"] = cursor
            answer = ask(rpc.LIST_ID + page, "model/list", params)
            try:
                result = answer["result"]
                _add(models, result["data"])
                cursor = result.get("nextCursor")
            except (KeyError, TypeError, AttributeError) as error:
                raise SessionHostError(
                    "Codex listed its models in a form cdeck does not understand."
                ) from error
            if not cursor:
                break
        return tuple(models.values())
    finally:
        rpc._end(process)


def _add(models: dict[str, ModelChoice], data: list[dict]) -> None:
    if not isinstance(data, list):
        raise TypeError("The listing is not a list.")
    for entry in data:
        if entry.get("hidden") is True:
            continue
        model = entry["id"]
        if not isinstance(model, str) or not model:
            raise TypeError("A model has no id.")
        name = entry.get("displayName")
        models.setdefault(
            model, ModelChoice(model, name if isinstance(name, str) and name else model)
        )
