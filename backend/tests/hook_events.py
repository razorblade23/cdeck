"""Claude Code's events, and a stand-in `claude` that reports them to the hooks its Session was
launched with. The `session` fixture in `conftest.py` provides such a Session.
"""

import json
import uuid
from pathlib import Path
from typing import Any

from test_sync_timer import wait_until
from tmux_server import CONVERSATION_ID, Tmux, new

from cdeck.session_host import LiveSession, NewConversation


def event(name: str, **fields: Any) -> dict[str, Any]:
    """An event as Claude Code gives it to a hook."""
    return {
        "session_id": CONVERSATION_ID,
        "transcript_path": f"/home/me/.claude/projects/p/{CONVERSATION_ID}.jsonl",
        "cwd": "/home/me/p",
        "hook_event_name": name,
        **fields,
    }


def session_start(source: str = "startup") -> dict[str, Any]:
    return event("SessionStart", source=source, model="claude-opus-4")


def prompt_submitted(prompt: str = "go on") -> dict[str, Any]:
    return event("UserPromptSubmit", permission_mode="default", prompt=prompt)


def turn_ended(*background: dict[str, str], **fields: Any) -> dict[str, Any]:
    """Claude Code's `Stop` event, listing the background tasks still in flight."""
    return event("Stop", stop_hook_active=False, background_tasks=list(background), **fields)


def background_task(kind: str, id: str, status: str = "running") -> dict[str, str]:
    """A background task as Claude Code lists it. A subagent's id is its `agent_id`."""
    return {"id": id, "type": kind, "status": status, "description": "look around"}


def subagent_task(agent: dict[str, str], status: str = "running") -> dict[str, str]:
    return background_task("subagent", agent["agent_id"], status)


def permission_asked(tool: str = "Bash", **fields: Any) -> dict[str, Any]:
    """Claude Code's `PermissionRequest` event: of a permission prompt, a question or a plan that
    awaits approval.
    """
    return event(
        "PermissionRequest", permission_mode="default", tool_name=tool, tool_input={}, **fields
    )


SUBAGENT = {"agent_id": "a1b2c3", "agent_type": "general-purpose"}
OTHER_SUBAGENT = {"agent_id": "d4e5f6", "agent_type": "Explore"}


def tool_ended(tool: str = "Bash", ending: str = "PostToolUse", **fields: Any) -> dict[str, Any]:
    """Claude Code's event for a tool call that has run, whether it succeeded or failed."""
    return event(
        ending,
        permission_mode="default",
        tool_name=tool,
        tool_input={},
        tool_use_id=f"toolu_{uuid.uuid4().hex}",
        **fields,
    )


def batch_ended(**fields: Any) -> dict[str, Any]:
    """Claude Code's `PostToolBatch` event: every tool call of a batch is over."""
    return event("PostToolBatch", permission_mode="default", tool_calls=[], **fields)


def input_asked(server: str = "tracker", **fields: Any) -> dict[str, Any]:
    """Claude Code's `Elicitation` event: an MCP server asks the user for input."""
    return event("Elicitation", mcp_server_name=server, message="Which one?", **fields)


def input_given(server: str = "tracker", action: str = "accept", **fields: Any) -> dict[str, Any]:
    """Claude Code's `ElicitationResult` event: the user has answered an MCP server."""
    return event("ElicitationResult", mcp_server_name=server, action=action, **fields)


def shell_started(id: str, **fields: Any) -> dict[str, Any]:
    """Claude Code's `PostToolUse` event of a command it left running in the background."""
    response = {"stdout": "", "stderr": "", "interrupted": False, "backgroundTaskId": id}
    return tool_ended("Bash", tool_response=response, **fields)


def powershell_started(id: str, **fields: Any) -> dict[str, Any]:
    """As `shell_started`, of a command of the PowerShell tool. Not recorded from a run: the shape
    is as read from Claude Code 2.1.332.
    """
    return {**shell_started(id, **fields), "tool_name": "PowerShell"}


def monitor_started(id: str, **fields: Any) -> dict[str, Any]:
    """Claude Code's `PostToolUse` event of a `Monitor` call."""
    response = {"taskId": id, "timeoutMs": 120000, "persistent": False}
    return tool_ended("Monitor", tool_response=response, **fields)


def subagent_started(agent: dict[str, str]) -> dict[str, Any]:
    """Claude Code's `SubagentStart` event, of a subagent that starts or resumes."""
    return event("SubagentStart", **agent)


def subagent_ended(agent: dict[str, str], *background: dict[str, str]) -> dict[str, Any]:
    """Claude Code's `SubagentStop` event."""
    return event(
        "SubagentStop",
        stop_hook_active=False,
        agent_transcript_path="/home/me/.claude/projects/p/agent.jsonl",
        background_tasks=list(background),
        **agent,
    )


# As of an agent Claude Code runs for its own ends, about a second after every turn's end.
HELPER = {"agent_id": "9f8e7d", "agent_type": ""}


def notified(notification_type: str = "permission_prompt") -> dict[str, Any]:
    """Claude Code's `Notification` event."""
    return event(
        "Notification",
        message="Claude needs your permission",
        notification_type=notification_type,
    )


def turn_failed(error: str = "rate_limit") -> dict[str, Any]:
    """Claude Code's `StopFailure` event: an API error ended the turn."""
    return event("StopFailure", error=error, last_assistant_message="API Error")


def codex_event(name: str, **fields: Any) -> dict[str, Any]:
    """An event as Codex gives it to a hook, as recorded from Codex 0.174."""
    return {
        "session_id": CONVERSATION_ID,
        "transcript_path": f"/home/me/.codex/sessions/rollout-{CONVERSATION_ID}.jsonl",
        "cwd": "/home/me/p",
        "hook_event_name": name,
        "model": "gpt-6",
        "permission_mode": "default",
        **fields,
    }


def codex_prompt_submitted(prompt: str = "go on") -> dict[str, Any]:
    return codex_event("UserPromptSubmit", turn_id="t1", prompt=prompt)


def codex_turn_ended(reply: str = "Done.") -> dict[str, Any]:
    return codex_event("Stop", turn_id="t1", stop_hook_active=False, last_assistant_message=reply)


def codex_tool(ending: str = "PostToolUse") -> dict[str, Any]:
    """Codex's `PreToolUse` or `PostToolUse` event of a command."""
    return codex_event(
        ending, turn_id="t1", tool_name="Bash", tool_input={"command": "ls"}, tool_use_id="c1"
    )


def codex_permission_asked() -> dict[str, Any]:
    return codex_event(
        "PermissionRequest", turn_id="t1", tool_name="Bash", tool_input={"command": "rm x"}
    )


class StandIn:
    """A running stand-in `claude`, which the test has report events."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory  # its working directory

    def report(self, *events: dict[str, Any], at_once: bool = False) -> None:
        """Have Claude Code report the events, each after the last one's hooks have ended unless
        `at_once`. Every event's hook must run, succeed and print nothing.
        """
        outcomes = self.send(*events, at_once=at_once)
        wait_until(outcomes.exists)
        assert json.loads(outcomes.read_text()) == [SILENT_SUCCESS] * len(events)

    def send(self, *events: dict[str, Any], at_once: bool = False) -> Path:
        """Ask for the events to be reported, and return where the outcomes will appear."""
        return self._ask({"events": events, "at_once": at_once})

    def status_line(self, data: object, **env: str) -> dict[str, Any]:
        """Have Claude Code run the status line command with `data` on standard input, as JSON
        unless it is a string, and return how it ended.
        """
        given = data if isinstance(data, str) else json.dumps(data)
        outcomes = self._ask({"status_line": given, "env": env})
        wait_until(outcomes.exists)
        [outcome] = json.loads(outcomes.read_text())
        return outcome

    def _ask(self, asked: dict[str, Any]) -> Path:
        request = self.directory / f"{uuid.uuid4().hex}.events"
        draft = request.with_suffix(".draft")
        draft.write_text(json.dumps(asked))
        draft.rename(request)
        return request.with_suffix(".outcomes")


class Session(StandIn):
    """A launched Session."""

    def __init__(
        self, tmux: Tmux, directory: Path, task_id: int = 1, *, codex: bool = False
    ) -> None:
        super().__init__(directory)
        self.task_id = task_id
        self.host = tmux.codex_host() if codex else tmux.host()
        self.host.launch(
            task_id, str(directory), NewConversation(None, "Task: t") if codex else new()
        )

    def listed(self) -> LiveSession:
        [found] = [s for s in self.host.live_sessions() if s.task_id == self.task_id]
        return found

    def state(self) -> str | None:
        reported = self.listed().reported
        return None if reported is None else reported.state


SILENT_SUCCESS = {"status": 0, "stdout": "", "stderr": ""}
