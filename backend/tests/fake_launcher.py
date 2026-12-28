"""A launch adapter for an Agent that is not Claude Code, and the stand-in program it launches."""

import json
import sys
from itertools import count
from pathlib import Path

from cdeck.agents.launcher import AgentCommand, Launch, ModelChoice

# Run in a Session in the Agent's place. It writes down how it was run, then, as an adapter's
# programs inside a Session do, reports through `cdeck.agents.reporting`, and stays until the
# Session ends.
STAND_IN_AGENT = """
import json, os, sys, time
from pathlib import Path

from cdeck.agents import reporting

record, tmux, directory, key, task_id, launched_at, settings, conversation, *prompt = sys.argv[1:]
destination = reporting.ExchangeDestination(directory, key, int(task_id), float(launched_at))
with reporting.own_pane(tmux) as found:
    pane, _ = found
    reporting.save_prompt(destination, " ".join(prompt))
    reporting.save_exchange(destination, "stand-in reply")
    limit = reporting.LimitRecord(used=7, resets_at=2000000000, reported_at=1900000000)
    usage = reporting.UsageRecord(context=42, five_hour=limit, seven_day=None, model="Stand-in 1")
    reporting.set_options(
        tmux,
        pane,
        {
            reporting.CONVERSATION: conversation,
            reporting.USAGE: reporting.encode_usage(usage),
            reporting.STATE: reporting.encode_state("ready", 1900000000),
        },
    )
ran = {
    "cwd": os.getcwd(),
    "greeting": os.environ.get("STAND_IN_GREETING"),
    "settings": Path(settings).read_text(),
    "conversation": conversation,
    "prompt": prompt,
}
Path(record + ".tmp").write_text(json.dumps(ran))
Path(record + ".tmp").rename(record)
time.sleep(60)
"""


class FakeLauncher:
    """Launches the stand-in, or `program` if given, in the way of an Agent of its own."""

    display_name = "Stand-in Agent"
    max_prompt_bytes = 2000
    models = (ModelChoice("stand-in-large", "Large"), ModelChoice("stand-in-small", "Small"))

    def __init__(self, directory: Path | None = None, program: str = STAND_IN_AGENT) -> None:
        self._directory = directory  # where the stand-in writes down how it was run
        self._program = program
        self._ids = count(1)
        self.models_launched: list[str | None] = []  # each launch's `Launch.model`, in order

    @property
    def record(self) -> Path:
        assert self._directory is not None
        return self._directory / "stand-in.json"

    def read_record(self) -> dict:
        return json.loads(self.record.read_text())

    def new_conversation_id(self) -> str:
        return f"chat:{next(self._ids)}"  # no UUID

    def skill_invocation(self, skill: str) -> str:
        return f"use {skill}: "

    def shows_stashed_draft(self, screen: str) -> bool:
        return False

    def command(self, launch: Launch) -> AgentCommand:
        self.models_launched.append(launch.model)
        conversation = launch.conversation
        prompt = getattr(conversation, "prompt", None)
        argv = [
            *(sys.executable, "-c", self._program, str(self.record), launch.tmux),
            *map(str, launch.destination),
            launch.save_settings("stand-in settings"),
            conversation.id,
            *([] if prompt is None else [prompt]),
        ]
        return AgentCommand(argv, {"STAND_IN_GREETING": "hello"})
