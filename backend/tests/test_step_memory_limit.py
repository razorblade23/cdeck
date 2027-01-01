"""The systemd scope of each step and its memory limit (ADR-0083). The tests that need the user's
systemd manager skip without one. Those that use up memory do so under a small limit of their own,
with programs that take twice that and no more, and never rely on the machine running out.
"""

import contextlib
import importlib.util
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import stand_in_claude
import stand_in_codex
from fake_github import FakeGitHub
from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from run_helpers import (
    GOOD_OUTPUT,
    attempt_directory,
    dispatched,
    finished,
    get_run,
    retry_run,
    wait_for_calls,
)
from test_run_restarts import restarted
from test_step_supervisor import ADAPTER, alive, python, supervised
from test_stopping_steps import a_project
from test_sync_timer import wait_until
from test_tasks import make_task
from test_verify_steps import (
    acts,
    flow,
    git,  # noqa: F401
    goes,
    only_attempt,
    start,
    stored,
    wait_for_goes,
)
from worktree_helpers import deleted

from cdeck.agents import step_scope, supervisor
from cdeck.agents.registry import CLAUDE_CODE
from cdeck.board import step_memory
from cdeck.git import GitCli
from cdeck.workflows import records

pytestmark = pytest.mark.heavy

MB = 1024**2
LIMIT = 300 * MB
TWICE = 2 * LIMIT
EAT = [sys.executable, "-c", f"b'x' * {TWICE}"]
SAID = "It reached its limit of 0.293 GB. The limit is in Settings, under Memory per step."


@pytest.fixture
def systemd() -> None:
    if problem := step_scope.problem():
        pytest.skip(f"No memory limit can be set here: {problem}")


@pytest.fixture
def small_limit(systemd: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step_memory, "limit_bytes", lambda session: LIMIT)


@pytest.fixture
def tasks(client: TestClient, tmp_path: Path, workflows: Path) -> list[int]:
    project = a_project(client, tmp_path, workflows)
    runs = client.app.state.runs
    runs._agent_step_limit = runs._read_only_step_limit = 2  # the two run side by side
    return [make_task(client, project["id"], title)["id"] for title in ("One", "Two")]


def status_of(directory: Path, name: str = "status.json") -> dict[str, Any]:
    wait_until(lambda: "scope" in (records.read_json(directory, name) or {}), seconds=20)
    status = records.read_json(directory, name)
    assert status is not None
    return status


def listed(scope: str) -> str:
    """What systemd still knows of the unit, and only of this one."""
    return subprocess.run(
        ["systemctl", "--user", "list-units", "--all", "--no-legend", "--plain", scope],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def gone(scope: str) -> None:
    wait_until(lambda: not listed(scope), seconds=20)


def cgroup_of(pid: int) -> str:
    return Path(f"/proc/{pid}/cgroup").read_text().strip()


def passes(claude: Path, **more: Any) -> dict[str, Any]:
    return {"lines": [stand_in_claude.init(), stand_in_claude.result(GOOD_OUTPUT)], **more}


def step_of(run: dict) -> dict:
    return run["steps"][0]


def two_steps(
    client: TestClient, claude: Path, tasks: list[int], tmp_path: Path, second: dict
) -> tuple[dict, dict, Path]:
    """A Run whose Agent waits for the file returned, and then a second that does as `second`."""
    release = tmp_path / "release"
    stand_in_claude.script(claude, sequence=[passes(claude, linger_until=str(release)), second])
    first = dispatched(client, tasks[0], "triage")
    wait_for_calls(claude, 1)
    return first, dispatched(client, tasks[1], "triage"), release


def test_two_steps_and_cdeck_are_in_three_cgroups_each_step_with_the_limit(
    client: TestClient, claude: Path, tasks: list[int], tmp_path: Path, small_limit: None
) -> None:
    release = tmp_path / "release"
    stand_in_claude.script(claude, **passes(claude, linger_until=str(release)))
    runs = [dispatched(client, task, "triage") for task in tasks]
    wait_for_calls(claude, 2)
    statuses = [status_of(attempt_directory(run)) for run in runs]
    groups = [cgroup_of(status["pid"]) for status in statuses]

    assert len({cgroup_of(os.getpid()), *groups}) == 3
    for status, group in zip(statuses, groups, strict=True):
        assert group.endswith(f"{status['scope']}/supervisor")
        assert status["memory_limit"] == LIMIT
        # What the step starts is beside its supervisor, which the limit is not to kill.
        work = (Path("/sys/fs/cgroup") / group.removeprefix("0::/")).with_name("work")
        assert int((work / "memory.max").read_text()) == LIMIT
        assert (work / "cgroup.procs").read_text().split()

    release.touch()
    for run, status in zip(runs, statuses, strict=True):
        assert finished(client, run["id"])["state"] == "completed"
        gone(status["scope"])


def test_a_step_that_runs_out_of_memory_fails_alone_and_keeps_what_it_reported(
    client: TestClient, claude: Path, tasks: list[int], tmp_path: Path, small_limit: None
) -> None:
    first, second, release = two_steps(client, claude, tasks, tmp_path, passes(claude, eat=TWICE))
    scope = status_of(attempt_directory(second))["scope"]

    failed = finished(client, second["id"])

    step = step_of(failed)
    assert failed["state"] == "failed"
    assert step["failure_reason"] == "out_of_memory"
    assert step["failure_message"] == f"The step ran out of memory. {SAID}"
    [attempt] = step["attempts"]
    assert (attempt["state"], attempt["turns"], attempt["cost_usd"]) == ("failed", 3, 0.0123)
    gone(scope)
    release.touch()
    assert finished(client, first["id"])["state"] == "completed"

    stand_in_claude.script(claude, **passes(claude))  # and you may Retry it, as any failed step
    assert retry_run(client, second["id"]).status_code == 200
    assert finished(client, second["id"])["state"] == "completed"


def hungry_judge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    """Have the supervisor itself take the memory, in the Claude Code adapter's `judge`."""
    adapter = client.app.state.runs._adapters[CLAUDE_CODE]
    path = tmp_path / "hungry_adapter.py"
    path.write_text(
        "import importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('real', {adapter.module_path!r})\n"
        "real = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(real)\n"
        "globals().update({k: v for k, v in vars(real).items() if not k.startswith('__')})\n"
        "def judge(*args):\n"
        f"    b'x' * {TWICE}\n"
        "    return real.judge(*args)\n"
    )
    monkeypatch.setattr(type(adapter), "module_path", property(lambda self: str(path)))


@pytest.mark.parametrize("swept_first", [False, True], ids=["looked", "swept at startup first"])
def test_a_killed_supervisor_that_ran_out_of_memory_says_so(
    client: TestClient,
    claude: Path,
    tasks: list[int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    small_limit: None,
    swept_first: bool,
) -> None:
    hungry_judge(tmp_path, monkeypatch, client)
    stand_in_claude.script(claude, **passes(claude))
    run = dispatched(client, tasks[0], "triage")
    status = status_of(attempt_directory(run))
    wait_until(
        lambda: not records.supervisor_alive(status["pid"], attempt_directory(run)), seconds=30
    )
    assert records.read_json(attempt_directory(run), "outcome.json") is None
    if swept_first:
        records.clean_up_after_all_supervisors()

    failed = finished(client, run["id"])

    assert step_of(failed)["failure_reason"] == "out_of_memory"
    assert step_of(failed)["failure_message"] == f"The step ran out of memory. {SAID}"
    assert not Path(
        records.read_json(attempt_directory(run), "status.json")["temporary_directory"]
    ).exists()
    gone(status["scope"])


def test_a_step_that_ran_out_of_memory_while_cdeck_was_down_is_found_by_the_next_one(
    client: TestClient,
    claude: Path,
    tasks: list[int],
    tmp_path: Path,
    database_file: Path,
    github: FakeGitHub,
    git: GitCli,  # noqa: F811
    push_sender: FakePushSender,
    small_limit: None,
) -> None:
    release = tmp_path / "release"
    stand_in_claude.script(claude, **passes(claude, wait_for=str(release), eat=TWICE))
    run = dispatched(client, tasks[0], "triage")
    status = status_of(attempt_directory(run))

    with restarted(tmp_path, database_file, github, git, push_sender) as again:
        release.touch()
        assert step_of(finished(again, run["id"]))["failure_reason"] == "out_of_memory"
    gone(status["scope"])


def test_verify_commands_that_run_out_of_memory_get_no_round(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path, small_limit: None
) -> None:
    acts(codex, commit={"new": "x"})
    command = f'{sys.executable} -c "b\\"x\\" * {TWICE}"'

    run = finished(client, start(client, tmp_path, workflows, flow(command))["id"], timeout=60)

    assert step_of(run)["failure_reason"] == "out_of_memory", run
    assert step_of(run)["failure_message"] == f"The step ran out of memory. {SAID}"
    assert only_attempt(run)["verification"] is None
    assert len(stand_in_codex.calls(codex)) == 1
    directory = Path(stored(client).directory)
    assert records.read_json(directory, "verify-request.json")["memory_limit"] == LIMIT
    gone(status_of(directory, "verify-status.json")["scope"])


def test_commands_of_an_earlier_cdeck_that_ran_out_of_memory_are_not_started_again(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path, small_limit: None
) -> None:
    acts(codex, commit={"new": "x"})
    # The supervisor, the parent of the command's shell, is killed after the kill for memory.
    command = (
        f'trap "" TERM; echo go >> {tmp_path}/goes; while [ ! -f {tmp_path}/gate ]; '
        f'do sleep 0.05; done; {sys.executable} -c "b\\"x\\" * {TWICE}"; kill -9 $PPID; sleep 5'
    )
    run = start(client, tmp_path, workflows, flow(command))
    wait_for_goes(client, tmp_path, 1)  # started by this cdeck
    directory = Path(stored(client).directory)
    status = status_of(directory, "verify-status.json")

    client.app.state.runs.instance = "started again"
    (tmp_path / "gate").touch()  # with no look until the supervisor is gone
    wait_until(lambda: not records.supervisor_alive(status["pid"], directory), seconds=30)
    assert records.read_json(directory, "verify-outcome.json") is None

    done = finished(client, run["id"], timeout=60)

    assert step_of(done)["failure_reason"] == "out_of_memory", done
    assert goes(tmp_path) == 1
    gone(status["scope"])


def test_a_cancel_ends_what_is_in_a_session_of_its_own_and_leaves_no_scope(
    client: TestClient, claude: Path, tasks: list[int], tmp_path: Path, systemd: None
) -> None:
    pid_file = tmp_path / "detached"
    stand_in_claude.script(claude, detach=str(pid_file), lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, tasks[0], "triage")
    status = status_of(attempt_directory(run))
    wait_until(lambda: pid_file.exists() and pid_file.read_text() != "", seconds=20)

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200

    wait_until(lambda: not alive(int(pid_file.read_text())), seconds=30)
    gone(status["scope"])


@pytest.mark.parametrize("cancelled", [False, True], ids=["running", "cancelled"])
def test_a_killed_supervisors_scope_is_closed_with_all_it_left_running(
    client: TestClient,
    claude: Path,
    tasks: list[int],
    tmp_path: Path,
    systemd: None,
    cancelled: bool,
) -> None:
    pid_file = tmp_path / "detached"
    stand_in_claude.script(
        claude,
        detach=str(pid_file),
        ignore_sigint=True,
        ignore_sigterm=True,
        lines=[stand_in_claude.init()],
        hang=True,
    )
    run = dispatched(client, tasks[0], "triage")
    status = status_of(attempt_directory(run))
    wait_until(lambda: pid_file.exists() and pid_file.read_text() != "", seconds=20)
    if cancelled:
        assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    os.kill(status["pid"], signal.SIGKILL)
    wait_until(
        lambda: not records.supervisor_alive(status["pid"], attempt_directory(run)), seconds=20
    )

    client.app.state.runs.look()

    wait_until(lambda: not alive(int(pid_file.read_text())), seconds=20)
    gone(status["scope"])
    if not cancelled:
        assert step_of(get_run(client, run["id"]))["failure_reason"] == "interrupted"


# --- when systemd can't be asked -----------------------------------------------------------------


def unanswered(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """From here on, no call of systemd by cdeck itself is answered. The calls made."""
    calls: list[list[str]] = []

    def call(command: list[str]) -> step_scope.Reply:
        calls.append(command)
        return step_scope.Reply(timed_out=True)

    monkeypatch.setattr(step_scope, "_call", call)
    return calls


def test_a_scope_that_could_not_be_asked_about_is_closed_once_it_can(
    client: TestClient,
    claude: Path,
    tasks: list[int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    small_limit: None,
) -> None:
    hungry_judge(tmp_path, monkeypatch, client)
    stand_in_claude.script(claude, **passes(claude))
    run = dispatched(client, tasks[0], "triage")
    directory = attempt_directory(run)
    status = status_of(directory)
    wait_until(lambda: not records.supervisor_alive(status["pid"], directory), seconds=30)

    with monkeypatch.context() as silent:
        unanswered(silent)
        failed = finished(client, run["id"])
    assert step_of(failed)["failure_reason"] == "interrupted"
    assert not (directory / records.CLOSED_FILE).exists()
    assert listed(status["scope"])

    client.app.state.runs.look()

    gone(status["scope"])
    assert records.out_of_memory(directory) == SAID


def test_deleting_a_task_asks_systemd_nothing_and_keeps_the_record_until_its_scope_is_closed(
    client: TestClient,
    claude: Path,
    tasks: list[int],
    monkeypatch: pytest.MonkeyPatch,
    systemd: None,
) -> None:
    stand_in_claude.script(claude, lines=[stand_in_claude.init()], hang=True)
    run = dispatched(client, tasks[0], "triage")
    directory = attempt_directory(run)
    status = status_of(directory)
    os.kill(status["pid"], signal.SIGKILL)
    wait_until(lambda: not records.supervisor_alive(status["pid"], directory), seconds=20)

    with monkeypatch.context() as silent:
        calls = unanswered(silent)
        deleted(client, tasks[0])
        assert calls == []
        assert directory.is_dir()

    client.app.state.runs.look()

    gone(status["scope"])
    assert not directory.exists()


def test_an_ordinary_ended_attempt_asks_systemd_nothing(
    client: TestClient, claude: Path, tasks: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    stand_in_claude.script(claude, **passes(claude))
    calls = unanswered(monkeypatch)

    run = dispatched(client, tasks[0], "triage")

    assert finished(client, run["id"])["state"] == "completed"
    assert calls == []


def test_a_reply_lost_after_systemd_took_the_call_still_gives_the_step_its_scope(
    systemd: None,
) -> None:
    script = f"""
import importlib.util
spec = importlib.util.spec_from_file_location("s", {step_scope.__file__!r})
scopes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scopes)
call = scopes._call

def lose_the_reply(command):
    reply = call(command)
    return scopes.Reply(timed_out=True) if "StartTransientUnit" in command else reply

scopes._call = lose_the_reply
name = scopes.new_name()
scope, left = scopes.enter(name, {LIMIT})
print(name, scope is not None and scope.name == name and scope.limit == {LIMIT}, left)
"""

    done = subprocess.run(python(script), capture_output=True, text=True, timeout=30, check=True)

    name, entered, left = done.stdout.split()
    assert (entered, left) == ("True", "False")
    gone(name)


def test_a_scope_that_may_have_been_made_is_named_for_cdeck_to_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stub():
        spec = importlib.util.spec_from_file_location("stub_scope", step_scope.__file__)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.enter = lambda name, limit: (None, True)
        module.problem = lambda: None
        return module

    monkeypatch.setattr(supervisor, "_load_step_scope", stub)
    monkeypatch.setattr(signal, "signal", lambda *args: None)
    directory = tmp_path / "attempt"
    records.write_request(directory, {"argv": python("pass"), "limits": {"minutes": 1}})
    supervisor.run(str(directory), str(ADAPTER))
    asked: list[str] = []

    def close(name: str, limit: int | None) -> step_scope.Closing:
        asked.append(name)
        return step_scope.Closing(done=True)

    monkeypatch.setattr(step_scope, "close", close)
    status = supervised_status(directory)

    records.clean_up_after_supervisor(directory)

    assert status["scope"] is not None and status["memory_limit"] is None
    assert asked == [status["scope"]]


# --- nothing is left behind ----------------------------------------------------------------------


def test_commands_whose_supervisor_is_killed_leave_no_scope(
    client: TestClient, tmp_path: Path, workflows: Path, codex: Path, systemd: None
) -> None:
    acts(codex, commit={"new": "x"})
    command = f"echo go >> {tmp_path}/goes; while [ ! -f {tmp_path}/gate ]; do sleep 0.05; done"
    run = start(client, tmp_path, workflows, flow(command))
    wait_for_goes(client, tmp_path, 1)
    directory = Path(stored(client).directory)
    status = status_of(directory, "verify-status.json")

    os.kill(status["pid"], signal.SIGKILL)

    assert step_of(finished(client, run["id"]))["failure_reason"] == "verify_unavailable"
    gone(status["scope"])


def test_a_step_cancelled_as_it_ran_out_of_memory_leaves_no_scope(
    client: TestClient, claude: Path, tasks: list[int], tmp_path: Path, small_limit: None
) -> None:
    release = tmp_path / "release"
    stand_in_claude.script(
        claude,
        **passes(claude, wait_for=str(release), eat=TWICE, ignore_sigint=True, ignore_sigterm=True),
    )
    run = dispatched(client, tasks[0], "triage")
    wait_for_calls(claude, 1)
    directory = attempt_directory(run)
    status = status_of(directory)

    assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
    release.touch()
    wait_until(lambda: not records.supervisor_alive(status["pid"], directory), seconds=40)
    outcome = records.read_json(directory, "outcome.json")
    assert outcome is not None
    assert (outcome["result"], outcome["ran_out_of_memory"]) == ("cancelled", True)
    client.app.state.runs.look()

    gone(status["scope"])


# --- the supervisor alone ------------------------------------------------------------------------


def supervised_status(directory: Path) -> dict[str, Any]:
    status = records.read_json(directory, "status.json")
    assert status is not None
    return status


def test_the_time_limit_ends_what_is_in_a_session_of_its_own(tmp_path: Path, systemd: None) -> None:
    pid_file = tmp_path / "detached"
    script = (
        "import subprocess, time\n"
        "p = subprocess.Popen(['sleep', '60'], start_new_session=True)\n"
        f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    directory = tmp_path / "attempt"

    outcome = supervised(directory, {"argv": python(script), "limits": {"minutes": 0.02}})

    assert outcome["reason"] == "time_limit"
    wait_until(lambda: not alive(int(pid_file.read_text())), seconds=10)
    gone(supervised_status(directory)["scope"])


def test_a_child_that_runs_out_of_memory_is_named_even_if_the_command_ends_well(
    tmp_path: Path, systemd: None
) -> None:
    script = f"import subprocess; subprocess.run({EAT!r}); print('done')"
    directory = tmp_path / "attempt"

    outcome = supervised(directory, {"argv": python(script), "memory_limit": LIMIT})

    assert (outcome["result"], outcome["reason"]) == ("failed", "out_of_memory")
    assert outcome["message"] == SAID
    records.clean_up_after_supervisor(directory)  # systemd keeps it until asked
    gone(supervised_status(directory)["scope"])


def test_a_request_without_the_key_gets_the_default_limit(tmp_path: Path, systemd: None) -> None:
    directory = tmp_path / "attempt"

    supervised(directory, {"argv": python("pass")})

    assert supervised_status(directory)["memory_limit"] == step_scope.DEFAULT_LIMIT


def test_a_null_limit_gives_a_scope_without_one(tmp_path: Path, systemd: None) -> None:
    directory = tmp_path / "attempt"
    script = (
        "from pathlib import Path\n"
        "group = Path('/proc/self/cgroup').read_text().strip().removeprefix('0::/')\n"
        "print(group.split('/')[-1], (Path('/sys/fs/cgroup') / group / 'memory.max').read_text())\n"
    )

    outcome = supervised(directory, {"argv": python(script), "memory_limit": None})

    status = supervised_status(directory)
    assert outcome["result"] == "succeeded"
    assert status["memory_limit"] is None
    assert (directory / "raw.jsonl").read_text().split() == [status["scope"], "max"]


def test_without_a_user_bus_a_step_runs_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "nowhere"))
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", f"unix:path={tmp_path}/nowhere")
    directory = tmp_path / "attempt"

    outcome = supervised(directory, {"argv": python("print('hello')"), "memory_limit": LIMIT})

    status = supervised_status(directory)
    assert outcome["result"] == "succeeded"
    assert (status["scope"], status["memory_limit"]) == (None, None)
    assert [e["kind"] for e in records.read_events(directory)] == ["text"]


class _Unlimited:
    """A scope whose limit is not in force."""

    name, limit = "cdeck-step-stand-in.scope", None

    def ran_out(self) -> None:
        return None

    def end_others(self) -> None:
        pass

    def for_work(self) -> contextlib.AbstractContextManager[None]:
        return contextlib.nullcontext()


@pytest.mark.parametrize("scope", [None, _Unlimited()], ids=["no scope", "no limit in force"])
def test_a_step_says_it_has_no_limit_where_the_machine_normally_can(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scope: _Unlimited | None
) -> None:
    def stub():
        spec = importlib.util.spec_from_file_location("stub_scope", step_scope.__file__)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.enter = lambda name, limit: (scope, False)
        module.problem = lambda: None
        return module

    monkeypatch.setattr(supervisor, "_load_step_scope", stub)
    monkeypatch.setattr(signal, "signal", lambda *args: None)
    directory = tmp_path / "attempt"
    records.write_request(directory, {"argv": python("pass"), "limits": {"minutes": 1}})

    supervisor.run(str(directory), str(ADAPTER))

    [event] = records.read_events(directory)
    assert (event["kind"], event["text"]) == ("note", "This step has no memory limit.")
    assert records.read_json(directory, "outcome.json")["result"] == "succeeded"
    assert supervised_status(directory)["memory_limit"] is None


@pytest.mark.parametrize(
    ("events", "said"),
    [
        ("oom 0\noom_kill 1\n", "The whole machine had no memory left"),
        ("oom 3\noom_kill 1\n", "It reached its limit of 8 GB."),
        ("oom 3\noom_kill 0\n", None),
    ],
)
def test_which_memory_ran_out_is_read_from_the_cgroup(
    tmp_path: Path, events: str, said: str | None
) -> None:
    (tmp_path / "memory.events").write_text(events)

    told = step_scope.Scope("x.scope", tmp_path, 8 * step_scope.GIGABYTE).ran_out()

    assert told is None if said is None else told.startswith(said)
