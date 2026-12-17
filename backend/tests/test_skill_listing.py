"""The call with which the Session host lists the skills Claude Code offers.

A stand-in script takes the place of `claude`, so Claude is never run.
"""

import json
import re
import signal
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import httpx2
import pytest
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_condensing import STAYING, all_gone, claude_that
from test_sync_timer import wait_until

from cdeck.agents.claude_code.skill_listing import ClaudeCodeSkillLister
from cdeck.agents.skill_lister import Skill
from cdeck.config import Settings
from cdeck.main import create_app
from cdeck.session_errors import SessionHostError

pytestmark = pytest.mark.heavy


def lister(tmp_path: Path, claude: str, **options: object) -> ClaudeCodeSkillLister:
    directory = tmp_path / "global-skills"
    return ClaudeCodeSkillLister(claude_command=claude, global_listing_dir=directory, **options)


def answering(commands: list[dict]) -> str:
    """A stand-in's Python that records how it was run and answers the request with these."""
    answer = {
        "type": "control_response",
        "response": {
            "subtype": "success",
            "request_id": "1",
            "response": {"commands": commands},
        },
    }
    return f"""
given = sys.stdin.buffer.read().decode()
record = {{"argv": sys.argv[1:], "stdin": given, "cwd": os.getcwd(), "files": os.listdir()}}
(here / "record.json").write_text(json.dumps(record))
print(json.dumps({{"type": "system", "subtype": "something else"}}))
print({json.dumps(answer)!r})
"""


def command(name: str, description: str = "", **extra: object) -> dict:
    return {"name": name, "description": description, "argumentHint": "", **extra}


def record(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "stand-in" / "record.json").read_text())


def project_directory(tmp_path: Path) -> str:
    path = tmp_path / "project"
    path.mkdir()
    return str(path)


def test_every_command_but_the_built_in_ones_is_a_skill(tmp_path: Path) -> None:
    claude = claude_that(
        tmp_path,
        answering(
            [
                command("review", "Review the diff."),
                command("clear", "Clear.", builtin=True),
                command("tools:pr", "Write a PR body.", aliases=["pr"]),
                command("mine", "A custom command.", builtin=False),
                {"name": "bare"},
                command("review", "Listed twice."),
            ]
        ),
    )

    assert lister(tmp_path, claude).list_skills(project_directory(tmp_path)) == [
        Skill("review", "Review the diff."),
        Skill("tools:pr", "Write a PR body."),
        Skill("mine", "A custom command."),
        Skill("bare", ""),
    ]


def test_claude_is_asked_in_the_directory_without_a_prompt_or_a_trace(tmp_path: Path) -> None:
    claude = claude_that(tmp_path, answering([]))
    directory = project_directory(tmp_path)

    lister(tmp_path, claude).list_skills(directory)

    run = record(tmp_path)
    assert run["cwd"] == directory
    assert run["argv"] == [
        "-p",
        *("--input-format", "stream-json"),
        *("--output-format", "stream-json"),
        "--verbose",
        "--no-session-persistence",
        "--strict-mcp-config",
        *("--settings", '{"disableAllHooks": true}'),
    ]
    [line] = run["stdin"].splitlines()
    assert json.loads(line) == {
        "type": "control_request",
        "request_id": "1",
        "request": {"subtype": "initialize"},
    }


def test_global_skills_are_listed_in_an_empty_directory_of_cdecks_own(tmp_path: Path) -> None:
    claude = claude_that(tmp_path, answering([command("review")]))

    assert lister(tmp_path, claude).list_skills(None) == [Skill("review", "")]

    run = record(tmp_path)
    directory = Path(run["cwd"])
    assert directory == tmp_path / "global-skills"
    assert run["files"] == []
    assert directory.stat().st_mode & 0o777 == 0o700


def test_odd_text_is_read(tmp_path: Path) -> None:
    # A line separator, which JSON may hold unescaped, and a lone surrogate.
    answer = (
        '{"type":"control_response","response":{"subtype":"success","request_id":"1",'
        '"response":{"commands":[{"name":"a","description":"x y \\ud800"}]}}}'
    )
    claude = claude_that(tmp_path, f"sys.stdout.buffer.write({(answer + chr(10)).encode()!r})")

    assert lister(tmp_path, claude).list_skills(None) == [Skill("a", "x y ?")]


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("sys.exit('error: unknown option')", "status 1: error: unknown option"),
        ("", "printed nothing"),
        ("print('hello')", "did not list its skills: hello"),
        (
            "print(json.dumps({'type': 'control_response', 'response': "
            "{'subtype': 'error', 'request_id': '1', 'error': 'Unsupported'}}))",
            "could not list its skills: Unsupported",
        ),
        (
            "print(json.dumps({'type': 'control_response', 'response': "
            "{'subtype': 'success', 'request_id': '1', 'response': {}}}))",
            "does not understand",
        ),
        (
            "print(json.dumps({'type': 'control_response', 'response': "
            "{'subtype': 'success', 'request_id': '1', 'response': {'commands': [{}]}}}))",
            "does not understand",
        ),
    ],
    ids=["exit", "silent", "no-answer", "error-answer", "no-commands", "nameless"],
)
def test_a_listing_that_fails_says_why(tmp_path: Path, body: str, why: str) -> None:
    with pytest.raises(SessionHostError, match=why):
        lister(tmp_path, claude_that(tmp_path, body)).list_skills(None)


def test_a_listing_that_takes_too_long_fails_and_all_it_started_is_ended(
    tmp_path: Path,
) -> None:
    claude = claude_that(tmp_path, STAYING.format(deaf=False))

    with pytest.raises(SessionHostError, match="1.0 s"):
        lister(tmp_path, claude, timeout_seconds=1.0).list_skills(None)

    all_gone(tmp_path)


def test_a_listing_told_to_stop_fails_and_all_it_started_is_ended(tmp_path: Path) -> None:
    claude = claude_that(tmp_path, STAYING.format(deaf=False))
    stop = Event()

    with ThreadPoolExecutor() as pool:
        listing = pool.submit(lister(tmp_path, claude).list_skills, None, stop)
        wait_until(lambda: (tmp_path / "stand-in" / "pids").exists())
        stop.set()

        with pytest.raises(SessionHostError, match="told to stop"):
            listing.result(timeout=5)

    all_gone(tmp_path)


# Serves the app, whose `claude` is the stand-in at the path it is given. Its shutdown would wait
# half a minute for an answer that doesn't come.
SERVE = """
import sys
from pathlib import Path
import uvicorn
from cdeck.agents.claude_code.launching import ClaudeCodeLauncher
from cdeck.agents.claude_code.skill_listing import ClaudeCodeSkillLister
from cdeck.config import Settings
from cdeck.agents.registry import CLAUDE_CODE, claude_code_agent
from cdeck.main import create_app
from cdeck.session_host import TmuxSessionHost

settings = Settings(database_url="sqlite://", frontend_dist=sys.argv[3])
launcher = ClaudeCodeLauncher(claude_command=sys.argv[1])
host = TmuxSessionHost(launcher, exchange_dir=sys.argv[2])
lister = ClaudeCodeSkillLister(
    claude_command=sys.argv[1], global_listing_dir=Path(sys.argv[2]).parent / "global-skills"
)
agents = {CLAUDE_CODE: claude_code_agent(settings, installed=True, skill_lister=lister)}
app = create_app(settings, session_host=host, agents=agents)
uvicorn.run(app, host="127.0.0.1", port=0, timeout_graceful_shutdown=30)
"""


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT], ids=["term", "int"])
def test_shutting_down_ends_a_listing_under_way(tmp_path: Path, stop_signal: int) -> None:
    claude = claude_that(tmp_path, STAYING.format(deaf=False))
    arguments = [claude, str(tmp_path / "exchanges"), str(tmp_path / "no-dist")]
    server = subprocess.Popen(
        [sys.executable, "-c", SERVE, *arguments],
        cwd=tmp_path,
        stderr=subprocess.PIPE,
        text=True,
    )
    watchdog = threading.Timer(20, server.kill)  # no read of its log may wait for ever
    watchdog.start()
    try:
        for line in server.stderr:
            if found := re.search(r"running on http://127\.0\.0\.1:(\d+)", line):
                break
        else:
            pytest.fail("the server did not start")
        with ThreadPoolExecutor() as pool:
            url = f"http://127.0.0.1:{found[1]}/api/skills"
            answer = pool.submit(httpx2.post, url, timeout=15)
            wait_until(lambda: (tmp_path / "stand-in" / "pids").exists())

            server.send_signal(stop_signal)

            assert answer.result(timeout=5).json()["reason"] == "skills_unlisted"
        log = server.communicate(timeout=5)[1]
        assert "Application shutdown complete" in log
        assert "Traceback" not in log
    finally:
        watchdog.cancel()
        server.kill()
        server.wait()
    all_gone(tmp_path)


def test_a_missing_working_directory_is_named(tmp_path: Path) -> None:
    claude = claude_that(tmp_path, answering([]))
    gone = str(tmp_path / "gone")

    with pytest.raises(SessionHostError, match=f"{gone} does not exist"):
        lister(tmp_path, claude).list_skills(gone)


def test_a_claude_that_is_not_there_lists_nothing(tmp_path: Path) -> None:
    with pytest.raises(SessionHostError, match="not installed"):
        lister(tmp_path, "no-such-claude").list_skills(None)


def test_the_app_lists_skills_with_claude_code_unless_given_another_lister(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude = claude_that(tmp_path, answering([command("review")]))
    monkeypatch.setenv("PATH", str(Path(claude).parent))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    settings = Settings(
        database_url="sqlite://",
        frontend_dist=tmp_path / "no-dist",
        claude_args="--plugin-dir /x",  # for Sessions, and no part of a listing
    )

    with TestClient(create_app(settings, session_host=FakeSessionHost())) as client:
        response = client.post("/api/skills")

    assert response.json() == [{"name": "review", "description": ""}]
    assert record(tmp_path)["cwd"] == str(tmp_path / "data" / "cdeck" / "global-skills")
    assert "--plugin-dir" not in record(tmp_path)["argv"]
