"""A stand-in for `claude -p` for the tests of Agent steps, which never call the real one.

`install(directory)` puts an executable `claude` in the directory, which a test puts on PATH. The
stand-in notes how it was called in `calls.jsonl` beside it, then does what `scenario.json` beside
it says: print the lines, and end as asked. `script(...)` writes that scenario. A scenario with a
`sequence` of scenarios plays the nth for the nth call, and the last for any after it. A
scenario's `commit` (files by name, written and committed in the step's directory) stands for the
Agent's work.

It puts a stand-in `srt` beside it, which notes each call in `sandboxed.jsonl` with the settings it
was given and runs the command after `--` with no sandbox, or fails with the scenario's
`sandbox_error` (from its `sandbox_error_from_call`th call on, the first by default).
"""

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

PROGRAM = """#!{python}
import json, os, signal, sys, time
here = os.path.dirname(os.path.abspath(__file__))
line = sys.stdin.readline()  # the first stream-json user message; stdin stays open after it
try:
    message = json.loads(line)
    stdin = message["message"]["content"]
except (ValueError, KeyError, TypeError):
    message, stdin = None, line
argv = sys.argv[1:]
settings = None
if "--settings" in argv:
    try:
        settings = json.load(open(argv[argv.index("--settings") + 1]))
    except OSError:
        pass
with open(os.path.join(here, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"argv": argv, "cwd": os.getcwd(), "env": dict(os.environ),
                         "stdin": stdin, "message": message, "settings": settings}}) + "\\n")
scenario = json.load(open(os.path.join(here, "scenario.json")))
if "sequence" in scenario:
    made = sum(1 for _ in open(os.path.join(here, "calls.jsonl")))
    scenario = scenario["sequence"][min(made, len(scenario["sequence"])) - 1]
if scenario.get("ignore_sigint"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
if scenario.get("ignore_sigterm"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
for name in scenario.get("leave_files", []):
    open(name, "w").close()
while scenario.get("wait_for") and not os.path.exists(scenario["wait_for"]):
    time.sleep(0.02)
for name, text in scenario.get("write_files", {{}}).items():
    os.makedirs(os.path.dirname(os.path.abspath(name)), exist_ok=True)
    open(name, "w").write(text)
if scenario.get("commit"):
    import subprocess
    directory = argv[argv.index("--add-dir") + 1]
    for name, text in scenario["commit"].items():
        open(os.path.join(directory, name), "w").write(text)
    git = ["git", "-C", directory, "-c", "user.name=a", "-c", "user.email=a@b"]
    for args in (["add", "-A", "--", *scenario["commit"]], ["commit", "-m", "work"]):
        subprocess.run([*git, *args], check=True, capture_output=True)
for line in scenario.get("lines", []):
    print(line if isinstance(line, str) else json.dumps(line), flush=True)
    time.sleep(scenario.get("pause", 0))
# Each round of `steering` waits for one more user message on stdin, notes it in steering.jsonl,
# waits for `hold_echo_until` to exist, echoes it as Claude Code does with --replay-user-messages,
# and prints the round's `lines`.
for round_ in scenario.get("steering", []):
    sent = sys.stdin.readline()
    if not sent:
        break
    message = json.loads(sent)
    with open(os.path.join(here, "steering.jsonl"), "a") as f:
        f.write(json.dumps(message) + "\\n")
    for line in round_.get("lines_before_echo", []):
        print(line if isinstance(line, str) else json.dumps(line), flush=True)
    while round_.get("hold_echo_until") and not os.path.exists(round_["hold_echo_until"]):
        time.sleep(0.02)
    echo = {{"type": "user", "isReplay": True, "uuid": message["uuid"],
             "message": message["message"], "session_id": "s"}}
    print(json.dumps(echo), flush=True)
    for line in round_.get("lines", []):
        print(line if isinstance(line, str) else json.dumps(line), flush=True)
if scenario.get("detach"):  # a process in a session of its own, its id written to this file
    import subprocess
    detached = subprocess.Popen(["sleep", "60"], start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    open(scenario["detach"], "w").write(str(detached.pid))
if scenario.get("eat"):  # a child that takes this many bytes, and no more
    import subprocess
    subprocess.run([sys.executable, "-c", f"b'x' * {{scenario['eat']}}"])
for name in scenario.get("leave_files_after_lines", []):
    open(name, "w").close()
while scenario.get("linger_until") and not os.path.exists(scenario["linger_until"]):
    time.sleep(0.02)
if scenario.get("stderr"):
    print(scenario["stderr"], file=sys.stderr, flush=True)
if scenario.get("hang"):
    time.sleep(600)
sys.exit(scenario.get("exit_code", 0))
"""


SRT = """#!{python}
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[1:]
settings = json.load(open(argv[argv.index("--settings") + 1]))
scenario = json.load(open(os.path.join(here, "scenario.json")))
with open(os.path.join(here, "sandboxed.jsonl"), "a") as f:
    f.write(json.dumps({{"argv": argv, "env": dict(os.environ), "settings": settings}}) + "\\n")
made = sum(1 for _ in open(os.path.join(here, "sandboxed.jsonl")))
if scenario.get("sandbox_error") and made >= scenario.get("sandbox_error_from_call", 1):
    print(scenario["sandbox_error"], file=sys.stderr)
    sys.exit(1)
command = argv[argv.index("--") + 1:]
os.execvp(command[0], command)
"""


def install_srt_programs(directory: Path) -> None:
    """Empty programs for what the real `srt` needs on PATH, which the Sandbox checks for."""
    for name in ("rg", "bwrap", "socat"):
        program = directory / name
        program.write_text("#!/bin/sh\n")
        program.chmod(program.stat().st_mode | stat.S_IXUSR)


def install(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in (("claude", PROGRAM), ("srt", SRT)):
        program = directory / name
        program.write_text(text.format(python=sys.executable))
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
    install_srt_programs(directory)
    script(directory)
    return directory


def script(directory: Path, **scenario: Any) -> None:
    (directory / "scenario.json").write_text(json.dumps(scenario))


def _noted(path: Path) -> list[dict[str, Any]]:
    """The lines noted so far, without one that a stand-in is still writing."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().split("\n")[:-1]]


def calls(directory: Path) -> list[dict[str, Any]]:
    return _noted(directory / "calls.jsonl")


def sandboxed(directory: Path) -> list[dict[str, Any]]:
    """The calls of `srt`."""
    return _noted(directory / "sandboxed.jsonl")


def init(skills: list[str] | None = None, session_id: str = "s") -> dict[str, Any]:
    return {
        "type": "system",
        "subtype": "init",
        "session_id": session_id,
        "skills": skills if skills is not None else ["mattpocock-skills:triage"],
    }


def result(structured: dict | None = None, **more: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "done",
        "session_id": "s",
        "num_turns": 3,
        "duration_ms": 1200,
        "total_cost_usd": 0.0123,
        "usage": {"input_tokens": 10, "output_tokens": 20},
        "permission_denials": [],
    }
    if structured is not None:
        event["structured_output"] = structured
    return {**event, **more}


def tool_use(name: str, tool_input: dict[str, Any], tool_id: str = "t1") -> dict[str, Any]:
    block = {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input}
    return {"type": "assistant", "message": {"content": [block]}}


def steering_received(directory: Path) -> list[dict[str, Any]]:
    """The user messages the stand-in read after the prompt, as `steering` rounds asked for."""
    return _noted(directory / "steering.jsonl")


def in_path(directory: Path) -> str:
    return f"{directory}{os.pathsep}{os.environ.get('PATH', '')}"
