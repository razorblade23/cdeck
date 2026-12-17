"""A Model step's Attempt on a local Backend (ADR-0028): the builder, parser and judge that the
supervisor loads by path, as for an Agent step (ADR-0019), and the small program they run.

Only the standard library may be imported here, as the supervisor loads this file on its own, and
the program is this file run as a script. It reads the request's essentials on its standard input,
makes the one call to Ollama's chat API (`/api/chat`, no tools, the output schema as `format`,
temperature 0, `num_ctx` the Backend's context size) and prints one JSON line of what came of it:
`{"type": "answer", ...}` or `{"type": "error", "reason": ..., "message": ...}`. Its reasons are
`backend_not_answering`, `prompt_too_long` and `output_not_matching_schema`; the time limit and
Cancel are the supervisor's.

The request holds `backend`, `{name, address, model, context_size}`, besides the fields an Agent
step's has (see `cdeck.agents.step_adapter`). There is no conversation to resume and the program
takes no message, so the supervisor takes no Steering.
"""

import http.client
import json
import sys
import urllib.parse
from typing import Any

FORMAT = 1
CHARACTERS_PER_TOKEN = 3  # Ollama trims an overlong prompt without a word, so it is estimated
ANSWER_TOKENS = 1024  # what the context must leave room for, beyond the prompt
CONNECT_SECONDS = 10.0  # to reach the Backend; its answer may take as long as the time limit
GENTLE_SECONDS = 2.0
TERM_SECONDS = 5.0
SUMMARY_LENGTH = 500


class LocalModelStepAdapter:
    @property
    def module_path(self) -> str:
        """The file of the builder, parser and judge, which the supervisor loads."""
        return __file__


# --- the builder ---------------------------------------------------------------------------


def build(request: dict[str, Any], attempt_directory: str, temporary: str) -> dict[str, Any]:
    """What to run for the request. It has no use for the step's temporary directory."""
    backend = request["backend"]
    call = {
        "address": backend["address"],
        "model": backend["model"],
        "context_size": backend["context_size"],
        "prompt": request["prompt"],
        "schema": request.get("output_schema"),
    }
    return {
        # Isolated and without site packages, as the supervisor is: this file is all it needs.
        "argv": [sys.executable, "-I", "-S", __file__],
        "cwd": attempt_directory,
        "env": {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8"},
        "stdin": json.dumps(call) + "\n",
        "close_stdin_on": None,
        "gentle_signal": "SIGINT",
        "gentle_seconds": GENTLE_SECONDS,
        "term_seconds": TERM_SECONDS,
        "cleanup_empty_files": [],
    }


# --- the program ---------------------------------------------------------------------------


def estimated_tokens(prompt: str, schema: Any) -> int:
    """About 3 characters to a token, of the prompt and the schema that goes with it."""
    characters = len(prompt) + len(json.dumps(schema)) if schema else len(prompt)
    return -(-characters // CHARACTERS_PER_TOKEN)


def _error(reason: str, message: str) -> dict[str, Any]:
    return {"type": "error", "reason": reason, "message": message}


def ask(call: dict[str, Any]) -> dict[str, Any]:
    """The one line that comes of the call, without making it if the prompt can't fit.

    `answer_tokens` (Ollama's `num_predict`) and `think` are sent only when the call has them.
    """
    needed = estimated_tokens(call["prompt"], call.get("schema")) + ANSWER_TOKENS
    if needed > call["context_size"]:
        return _error(
            "prompt_too_long",
            f"The prompt is about {needed - ANSWER_TOKENS} tokens, which with room for the answer"
            f" does not fit the Backend's context of {call['context_size']}.",
        )
    body = {
        "model": call["model"],
        "messages": [{"role": "user", "content": call["prompt"]}],
        "stream": False,
        "options": {"temperature": 0, "num_ctx": call["context_size"]},
    }
    if call.get("schema"):
        body["format"] = call["schema"]
    # Only an Activity line (ADR-0034) gives these: a Model step's body is without them.
    if call.get("answer_tokens") is not None:
        body["options"]["num_predict"] = call["answer_tokens"]
    if call.get("think") is not None:
        body["think"] = call["think"]
    try:
        status, text = _post(call["address"], "/api/chat", body, call.get("answer_seconds"))
    except (OSError, http.client.HTTPException, ValueError) as error:
        return _error("backend_not_answering", f"{call['address']} did not answer: {error}")
    if status != 200:
        return _error(
            "backend_not_answering", f"{call['address']} answered {status}: {text[:SUMMARY_LENGTH]}"
        )
    try:
        reply = json.loads(text)
        content = reply["message"]["content"]
        if not isinstance(content, str):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        return _error(
            "backend_not_answering", f"{call['address']} gave a reply that is not a chat reply."
        )
    return {
        "type": "answer",
        "content": content,
        "done_reason": reply.get("done_reason"),
        "prompt_tokens": reply.get("prompt_eval_count"),
        "answer_tokens": reply.get("eval_count"),
        "duration_ms": _milliseconds(reply.get("total_duration")),
    }


def _milliseconds(nanoseconds: Any) -> int | None:
    return int(nanoseconds // 1_000_000) if isinstance(nanoseconds, int | float) else None


def _post(
    address: str, path: str, body: dict[str, Any], answer_seconds: float | None = None
) -> tuple[int, str]:
    """POST the JSON, with a short wait to connect and none for the answer: a small model on a
    CPU takes minutes, and the supervisor holds the time limit. An Activity line (ADR-0034) has
    no supervisor, so it gives `answer_seconds`, which it waits for each part of the answer.
    """
    url = urllib.parse.urlsplit(address)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ValueError(f"{address!r} is not an http or https address")
    kind = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    connection = kind(url.hostname, url.port, timeout=CONNECT_SECONDS)
    try:
        connection.connect()
        connection.sock.settimeout(answer_seconds)
        connection.request(
            "POST",
            url.path.rstrip("/") + path,
            json.dumps(body),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        return response.status, response.read().decode("utf-8", errors="replace")
    finally:
        connection.close()


def main() -> None:
    call = json.loads(sys.stdin.readline())
    print(json.dumps({"type": "started", "model": call["model"]}), flush=True)
    print(json.dumps(ask(call)), flush=True)


# --- the parser ----------------------------------------------------------------------------


def parse(line: str, request: dict[str, Any]) -> list[dict[str, Any]]:
    """cdeck's own events for one line of the program's output."""
    found = _json(line)
    if found is None:
        return []
    backend = request.get("backend") or {}
    if found.get("type") == "started":
        return [
            {
                "kind": "note",
                "text": f"Asking {backend.get('name')} ({found.get('model')}) at"
                f" {backend.get('address')}.",
            }
        ]
    if found.get("type") == "answer":
        return [
            {"kind": "text", "text": str(found.get("content"))},
            {
                "kind": "usage",
                "cost_usd": None,
                "tokens": _tokens(found),
            },
            {"kind": "turn_result"},
        ]
    if found.get("type") == "error":
        return [{"kind": "note", "text": str(found.get("message"))}]
    return []


# --- the judge -----------------------------------------------------------------------------


def judge(
    lines: list[str],
    exit_code: int | None,
    ended_by: str | None,
    stderr: str,
    request: dict[str, Any],
) -> dict[str, Any]:
    """How the Attempt ended. It cost nothing: not unknown, but none (ADR-0028), and there are
    no Plan readings and no conversation. The answer is the structured output if it is a JSON
    object; whether it matches the schema is checked by cdeck, as for any Step.
    """
    lines_found = [f for f in (_json(line) for line in lines) if f is not None]
    answer = next((f for f in lines_found if f.get("type") == "answer"), None)
    error = next((f for f in lines_found if f.get("type") == "error"), None)
    output = _object(answer.get("content")) if answer else None
    facts = {
        "conversation_id": None,
        "structured_output": output,
        "final_text": answer.get("content") if answer else None,
        "turns": 1 if answer else None,
        "duration_ms": answer.get("duration_ms") if answer else None,
        "cost_usd": None,
        "tokens": _tokens(answer) if answer else None,
        "permission_denials": [],
        "plan_limits_start": None,
        "plan_limits": None,
    }

    def outcome(kind: str, reason: str | None = None, message: str | None = None) -> dict:
        return {
            "format": FORMAT,
            "result": kind,
            "reason": reason,
            "reset": None,
            "message": message,
            "facts": facts,
        }

    if ended_by == "cancelled":
        return outcome("cancelled")
    if ended_by == "time_limit":
        return outcome("failed", "time_limit")
    if error is not None:
        return outcome("failed", error["reason"], error.get("message"))
    if answer is None:
        if exit_code is None or exit_code < 0 or exit_code in (130, 137, 143):
            return outcome("failed", "interrupted")
        return outcome("failed", "backend_not_answering", _tail(stderr))
    if output is None:
        reason = answer.get("done_reason")
        cut = " It was cut short by the context." if reason == "length" else ""
        return outcome(
            "failed", "output_not_matching_schema", f"The answer is not a JSON object.{cut}"
        )
    return outcome("succeeded")


def _object(text: Any) -> dict[str, Any] | None:
    value = _json(text) if isinstance(text, str) else None
    return value


def _tokens(answer: dict[str, Any] | None) -> dict[str, int] | None:
    found = {
        name: int(answer[key])
        for name, key in (("input", "prompt_tokens"), ("output", "answer_tokens"))
        if answer and isinstance(answer.get(key), int | float)
    }
    return found or None


def _json(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _tail(text: str, length: int = 500) -> str | None:
    text = text.strip()
    if not text:
        return None
    return text if len(text) <= length else "…" + text[-length:]


if __name__ == "__main__":
    main()
