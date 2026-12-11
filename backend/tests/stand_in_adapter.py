"""An Agent adapter for the tests of the supervisor, which knows no Agent: the supervisor loads it
by path as it would an Agent's. Its builder runs the command the request names, its parser gives
each line as text, and its judge says what the supervisor told it.
"""

import os


def build(request, attempt_directory):
    if request.get("fail_build"):
        raise RuntimeError("no way to build this")
    return {
        "argv": request["argv"],
        "cwd": request.get("cwd", attempt_directory),
        "env": {"PATH": os.environ.get("PATH", "")},
        "stdin": request.get("stdin"),
        "close_stdin_on": request.get("close_stdin_on"),
        "gentle_signal": "SIGINT",
        "gentle_seconds": request.get("gentle_seconds", 0.3),
        "term_seconds": request.get("term_seconds", 0.3),
        "cleanup_empty_files": request.get("cleanup_empty_files", []),
        "cleanup_directories": request.get("cleanup_directories", []),
    }


def message(text, message_id):
    """One line to write to the command's standard input for a Steering message."""
    return f"MSG {message_id} {text}\n"


def parse(line, request):
    if line.startswith("ECHO "):
        return [{"kind": "user_message", "id": line.split()[1]}]
    if "unreadable" in line:
        raise ValueError("cannot read this")
    if line.startswith("RESULT"):
        return [{"kind": "turn_result"}]
    return [{"kind": "text", "text": line.strip(), "stop": "STOP" in line}]


def judge(lines, exit_code, ended_by, stderr, request):
    return {
        "format": 1,
        "result": "failed" if ended_by else "succeeded",
        "reason": ended_by,
        "reset": None,
        "message": None,
        "facts": {"lines": len(lines), "exit_code": exit_code, "stderr": stderr},
    }
