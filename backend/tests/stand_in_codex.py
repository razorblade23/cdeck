"""A stand-in for `codex exec` for the tests of Codex Agent steps, which never call the real one.

Run as `codex sandbox ... -- COMMAND` it notes the call in `sandboxed.jsonl` and runs the command
with no sandbox, or fails with the scenario's `sandbox_error`. A scenario's `commit` (files by
name, written and committed in the step's directory) and `write` (written only) stand for the
Agent's work, `remove` (files removed and committed)
and `branches` (made where the step stands). A `sequence` of scenarios gives one to
each call in turn.

Run as `codex app-server` it answers the listing of skills with the `skills` of the scenario (by
default just `tdd`), noting it in `listings.jsonl`, not `calls.jsonl`.

`install(directory)` puts an executable `codex` in the directory, which a test puts on PATH. The
stand-in notes how it was called in `calls.jsonl` beside it (with the prompt it read on standard
input), then does what `scenario.json` beside it says: write the `rollouts` (conversation files,
by path, each a list of JSON lines), print the `lines` (pausing `pause` seconds after each), append
the `grow` lines to conversation files (by path, one line to each in turn, `grow_pause` seconds
apart, as Codex records a model call when it ends), wait for `wait_for` to exist, write
`last_message` to the file `-o` names, and end as asked. With `record_signals` it notes each
SIGINT or SIGTERM in `signals.txt` and ends with 1 at once. `script(...)` writes that scenario.
"""

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

PROGRAM = """#!{python}
import json, os, signal, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[1:]
if argv[:1] == ["app-server"]:  # the listing of skills, which is no call of a step
    scenario = json.load(open(os.path.join(here, "scenario.json")))
    with open(os.path.join(here, "listings.jsonl"), "a") as f:
        f.write(json.dumps({{"argv": argv, "cwd": os.getcwd()}}) + "\\n")
    names = scenario.get("skills", ["tdd"])
    skills = [{{"name": n, "description": "", "enabled": True}} for n in names]
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("method") == "initialize":
            print(json.dumps({{"id": message["id"], "result": {{}}}}), flush=True)
        elif message.get("method") == "skills/list":
            result = {{"data": [{{"cwd": os.getcwd(), "errors": [], "skills": skills}}]}}
            print(json.dumps({{"id": message["id"], "result": result}}), flush=True)
    sys.exit(0)
if argv[:1] == ["sandbox"]:  # no sandbox here: the command after `--` is run as it is
    scenario = json.load(open(os.path.join(here, "scenario.json")))
    with open(os.path.join(here, "sandboxed.jsonl"), "a") as f:
        f.write(json.dumps({{"argv": argv, "env": dict(os.environ)}}) + "\\n")
    if scenario.get("sandbox_error"):
        print(scenario["sandbox_error"], file=sys.stderr)
        sys.exit(1)
    command = argv[argv.index("--") + 1:]
    os.execvp(command[0], command)
stdin = sys.stdin.read()
with open(os.path.join(here, "calls.jsonl"), "a") as f:
    f.write(json.dumps({{"argv": argv, "cwd": os.getcwd(), "env": dict(os.environ),
                         "stdin": stdin}}) + "\\n")
scenario = json.load(open(os.path.join(here, "scenario.json")))
if "sequence" in scenario:  # the n-th call plays the n-th part, and later ones the last
    number = len(open(os.path.join(here, "calls.jsonl")).readlines())
    scenario = scenario["sequence"][min(number, len(scenario["sequence"])) - 1]
if scenario.get("ignore_sigint"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
if scenario.get("record_signals"):
    def note(number, frame):
        with open(os.path.join(here, "signals.txt"), "a") as f:
            f.write(signal.Signals(number).name + "\\n")
        sys.exit(1)  # as Codex does on an interrupt, printing no usage
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, note)
for name, lines in scenario.get("rollouts", {{}}).items():
    os.makedirs(os.path.dirname(name), exist_ok=True)
    open(name, "w").write("".join(json.dumps(line) + "\\n" for line in lines))
def git(*args):
    identity = ["-c", "user.name=a", "-c", "user.email=a@b"]
    subprocess.run(["git", *identity, *args], check=True, capture_output=True)
for name, content in scenario.get("commit", {{}}).items():
    open(name, "w").write(content)
    git("add", name)
    git("commit", "--allow-empty", "-m", name)
for name in scenario.get("remove", []):
    git("rm", "-f", name)
    git("commit", "-m", "remove " + name)
for name in scenario.get("branches", []):
    git("branch", name)
for name, content in scenario.get("write", {{}}).items():
    os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
    open(name, "w").write(content)
for line in scenario.get("lines", []):
    print(line if isinstance(line, str) else json.dumps(line), flush=True)
    time.sleep(scenario.get("pause", 0))
grow = scenario.get("grow", {{}})
for step in range(max([len(v) for v in grow.values()] or [0])):
    for name, lines in grow.items():
        if step < len(lines):
            os.makedirs(os.path.dirname(name), exist_ok=True)
            with open(name, "a") as f:
                f.write(json.dumps(lines[step]) + "\\n")
    time.sleep(scenario.get("grow_pause", 0.1))
while scenario.get("wait_for") and not os.path.exists(scenario["wait_for"]):
    time.sleep(0.02)
if "last_message" in scenario and "-o" in argv:
    open(argv[argv.index("-o") + 1], "w").write(scenario["last_message"])
if scenario.get("stderr"):
    print(scenario["stderr"], file=sys.stderr, flush=True)
sys.exit(scenario.get("exit_code", 0))
"""


def install(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    program = directory / "codex"
    program.write_text(PROGRAM.format(python=sys.executable))
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    script(directory)
    return directory


def script(directory: Path, **scenario: Any) -> None:
    (directory / "scenario.json").write_text(json.dumps(scenario))


def calls(directory: Path) -> list[dict[str, Any]]:
    path = directory / "calls.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def sandboxed(directory: Path) -> list[dict[str, Any]]:
    """The calls of `codex sandbox`."""
    path = directory / "sandboxed.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def listings(directory: Path) -> list[dict[str, Any]]:
    """The listings of skills the stand-in was asked for."""
    path = directory / "listings.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def signals(directory: Path) -> list[str]:
    """The signals the stand-in was sent, in order, where the scenario asked to `record_signals`."""
    path = directory / "signals.txt"
    return path.read_text().split() if path.exists() else []


def in_path(directory: Path) -> str:
    return f"{directory}{os.pathsep}{os.environ.get('PATH', '')}"


def thread_started(thread_id: str = "01a26570-0a45-7573-8c02-cee7f8d93a0d") -> dict[str, Any]:
    return {"type": "thread.started", "thread_id": thread_id}


def agent_message(text: str) -> dict[str, Any]:
    item = {"id": "item_0", "type": "agent_message", "text": text}
    return {"type": "item.completed", "item": item}


def command(text: str, output: str = "", exit_code: int = 0) -> dict[str, Any]:
    item = {
        "id": "item_1",
        "type": "command_execution",
        "command": text,
        "aggregated_output": output,
        "exit_code": exit_code,
        "status": "completed" if exit_code == 0 else "failed",
    }
    return {"type": "item.completed", "item": item}


def turn_completed(**usage: int) -> dict[str, Any]:
    tokens = {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 15, **usage}
    return {"type": "turn.completed", "usage": tokens}


def token_count(
    total: int, input_tokens: int | None = None, rate_limits: dict[str, Any] | None = None
) -> dict[str, Any]:
    """A `token_count` record of a conversation file, with the running totals after a model call."""
    used = {
        "input_tokens": input_tokens if input_tokens is not None else total - 5,
        "cached_input_tokens": 0,
        "output_tokens": 5,
        "reasoning_output_tokens": 0,
        "total_tokens": total,
    }
    info = {"total_token_usage": used, "last_token_usage": used, "model_context_window": 258400}
    payload: dict[str, Any] = {"type": "token_count", "info": info}
    if rate_limits is not None:
        payload["rate_limits"] = rate_limits
    return {"type": "event_msg", "payload": payload}
