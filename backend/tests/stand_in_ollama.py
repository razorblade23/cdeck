"""A stand-in for Ollama's chat API for the tests of local Attempts, which never call a real one.

`StandInOllama` serves `POST /api/chat` on a free local port, notes each request body in `calls`,
and answers as `reply` says: a JSON body of Ollama's shape by default, or `status` and `text` for
an error, or, while `hang` is set, nothing until the test calls `release()`.
"""

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class StandInOllama:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.paths: list[str] = []
        self.content: str = "{}"
        # Says the content for a request body, in place of `content`, where one stand-in has to
        # answer calls that want different outputs.
        self.respond: Callable[[dict[str, Any]], str] | None = None
        self.status = 200
        self.text: str | None = None  # a body of its own, sent as it is
        self.hang = False
        self._released = threading.Event()
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                stand_in.paths.append(self.path)
                stand_in.calls.append(json.loads(self.rfile.read(length)))
                if stand_in.hang:
                    stand_in._released.wait(30)  # then it answers as it would have
                body = stand_in.text
                if body is None:
                    body = json.dumps(
                        {
                            "model": stand_in.calls[-1].get("model"),
                            "message": {
                                "role": "assistant",
                                "content": (
                                    stand_in.respond(stand_in.calls[-1])
                                    if stand_in.respond
                                    else stand_in.content
                                ),
                            },
                            "done": True,
                            "done_reason": "stop",
                            "prompt_eval_count": 120,
                            "eval_count": 30,
                        }
                    )
                data = body.encode()
                self.send_response(stand_in.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def answer(self, output: dict[str, Any]) -> None:
        self.content = json.dumps(output)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._released.set()
        self._server.shutdown()
        self._server.server_close()

    def release(self) -> None:
        self._released.set()
