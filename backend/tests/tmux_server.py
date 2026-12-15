"""A private tmux server for tests of the real Session host, with a stand-in script in place of
`claude`, so Claude is never run. The `tmux` fixture in `conftest.py` provides one.
"""

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from test_sync_timer import wait_until

from cdeck.agents.claude_code.launching import ClaudeCodeLauncher
from cdeck.agents.codex.launching import CodexLauncher
from cdeck.session_host import NewConversation, TmuxSessionHost

CONVERSATION_ID = "0b9f6a52-3c41-4f0e-9d57-6a1e2b8c4d90"

# Records how it was run, apart from the settings it was given, then stays until the test lets it
# exit. Meanwhile it plays Claude Code's part in hooks: for each file of events the test puts in
# its working directory, it runs, with `sh` as Claude Code does, the hook commands its settings
# name for each event, and writes down how each one ended. For a file with a status line report, it
# runs the settings' status line command the same way.
STAND_IN = f"""#!{sys.executable}
import json, os, subprocess, sys, tempfile, time, tomllib
from pathlib import Path

here = Path(__file__).parent
argv = sys.argv[1:]
settings = {{}}
if "--settings" in argv:
    at = argv.index("--settings")
    given = argv[at + 1]  # the JSON itself, or the path of a file of it, as Claude Code takes
    settings = json.loads(given if given.startswith("{{") else Path(given).read_text())
    del argv[at : at + 2]
# As Codex takes its hooks: `-c hooks.<Event>=[{{hooks=[...]}}]`, in TOML.
for at, word in enumerate(argv):
    if at and argv[at - 1] == "-c" and word.startswith("hooks."):
        settings.setdefault("hooks", {{}}).update(tomllib.loads(word)["hooks"])
(here / "settings.json").write_text(json.dumps(settings))
record = {{"argv": argv, "cwd": os.getcwd()}}
(here / "record.tmp").write_text(json.dumps(record))
(here / "environment.json").write_text(json.dumps(dict(os.environ)))
(here / "record.tmp").rename(here / "record.json")


def start(hook, event):
    given = tempfile.TemporaryFile("w+")
    json.dump(event, given)
    given.seek(0)
    process = subprocess.Popen(
        ["/bin/sh", "-c", hook["command"]],
        stdin=given, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    return process, hook["timeout"]


def finish(process, timeout):
    stdout, stderr = process.communicate(timeout=timeout)
    return {{"status": process.returncode, "stdout": stdout, "stderr": stderr}}


while not (here / "exit").exists():
    for request in Path.cwd().glob("*.events"):
        asked = json.loads(request.read_text())
        outcomes, running = [], []
        if "status_line" in asked:
            ran = subprocess.run(
                ["/bin/sh", "-c", settings["statusLine"]["command"]],
                input=asked["status_line"], capture_output=True, text=True, timeout=10,
                env={{**os.environ, **asked["env"]}},
            )
            outcomes.append(
                {{"status": ran.returncode, "stdout": ran.stdout, "stderr": ran.stderr}}
            )
        for event in asked.get("events", []):
            for group in settings.get("hooks", {{}}).get(event["hook_event_name"], []):
                for hook in group["hooks"]:
                    running.append(start(hook, event))
                    if not asked["at_once"]:
                        outcomes.append(finish(*running.pop()))
        outcomes += [finish(*started) for started in running]
        request.with_suffix(".tmp").write_text(json.dumps(outcomes))
        request.unlink()
        request.with_suffix(".tmp").rename(request.with_suffix(".outcomes"))
    time.sleep(0.01)
"""


@dataclass
class Tmux:
    """A private tmux server, and the stand-in `claude` its Sessions run."""

    socket: str
    claude: Path
    config: Path

    @property
    def exchange_dir(self) -> Path:
        """Where the hosts of this server keep the exchanges Sessions save."""
        return self.config.parent / "exchanges"

    def host(
        self, *, claude_args: str = "", claude_command: str | None = None, **options: Any
    ) -> TmuxSessionHost:
        launcher = ClaudeCodeLauncher(
            claude_args=claude_args, claude_command=claude_command or str(self.claude)
        )
        return TmuxSessionHost(
            launcher,
            **{
                "socket_name": self.socket,
                "config_file": str(self.config),
                "watch_seconds": 0.2,
                "exchange_dir": self.exchange_dir,
                **options,
            },
        )

    def codex_host(self, **options: Any) -> TmuxSessionHost:
        """As `host`, running the stand-in as `codex`: it has the hooks Codex is given with `-c`
        report events, as it does for Claude Code's settings.
        """
        return TmuxSessionHost(
            CodexLauncher(codex_command=str(self.claude)),
            **{
                "socket_name": self.socket,
                "config_file": str(self.config),
                "watch_seconds": 0.2,
                "exchange_dir": self.exchange_dir,
                **options,
            },
        )

    def run(self, *args: str, input: str | None = None) -> subprocess.CompletedProcess[str]:
        """Use tmux as the user would, on the private server."""
        command = ["tmux", "-L", self.socket, "-f", str(self.config), *args]
        return subprocess.run(command, input=input, capture_output=True, text=True, timeout=10)

    def session_names(self) -> list[str]:
        return self.run("list-sessions", "-F", "#{session_name}").stdout.split()

    def record(self) -> dict[str, Any]:
        """How the stand-in was run."""
        path = self.claude.parent / "record.json"
        wait_until(path.exists)
        return json.loads(path.read_text())

    def environment(self) -> dict[str, str]:
        """The environment the stand-in last run was given."""
        self.record()
        return json.loads((self.claude.parent / "environment.json").read_text())

    def settings(self) -> dict[str, Any]:
        """The settings the stand-in last run was given through `--settings`."""
        self.record()
        return json.loads((self.claude.parent / "settings.json").read_text())

    def let_claude_exit(self) -> None:
        (self.claude.parent / "exit").touch()


def new(prompt: str = "Task: t") -> NewConversation:
    return NewConversation(CONVERSATION_ID, prompt)


def project_dir(tmp_path: Path, name: str = "project") -> Path:
    path = tmp_path / name
    path.mkdir()
    return path
