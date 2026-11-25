"""The part of the Session host adapter that runs inside a Session: the hook cdeck gives its
`claude`, which records the Session state on the Session's own tmux session (ADR-0005).

Claude Code runs this file as a program, with cdeck's interpreter, for each event it names, with
the event as JSON on standard input and waits for it. So it imports only the standard library,
and little of it.
"""

import fcntl
import json
import os
import subprocess
import sys
import time
from typing import Literal

SessionState = Literal["working", "ready"]

# A tmux pane option holding the Task's id, which tells Claude's pane from any the user adds.
CLAUDE_PANE = "@cdeck_claude"
# A tmux session option holding the Session's record, `<state>:<when it began, in Unix time>`.
RECORD = "@cdeck_state"

# Claude Code's events that say something of the Session state, by the names it gives them.
CONVERSATION_BEGAN = "SessionStart"
PROMPT_SUBMITTED = "UserPromptSubmit"
TURN_ENDED = "Stop"  # Claude Code's name for it: nothing to do with Stop, which ends a Session
EVENTS = (CONVERSATION_BEGAN, PROMPT_SUBMITTED, TURN_ENDED)

TMUX_TIMEOUT_SECONDS = 2


def state_after(event: dict) -> SessionState | None:
    """The state the event puts the Session in; None if it says nothing about that."""
    name = event.get("hook_event_name")
    if name == CONVERSATION_BEGAN:
        # Compaction begins the conversation anew in the middle of whatever Claude is doing.
        return None if event.get("source") == "compact" else "ready"
    if name == PROMPT_SUBMITTED:
        return "working"
    if name == TURN_ENDED and event.get("agent_id") is None:  # the main agent's turn
        return "ready"
    return None


def record(tmux: str, state: SessionState) -> None:
    """Record the state on the tmux session this runs in, if it is one of cdeck's Sessions. The
    time recorded stays unless the state changes.
    """
    server, pane = os.environ.get("TMUX"), os.environ.get("TMUX_PANE")
    if not server or not pane:  # not in tmux: whatever server tmux would find is not ours
        return
    # Hooks of one Session can run in parallel. They take turns, by locking the directory of the
    # server's socket, which needs no file of its own and is released however a hook ends.
    socket = server.rsplit(",", 2)[0]
    turn = os.open(os.path.dirname(socket), os.O_RDONLY)
    try:
        fcntl.flock(turn, fcntl.LOCK_EX)
        # The name comes last, as it may hold spaces.
        fields = f"#{{session_id}} #{{{CLAUDE_PANE}}} #{{{RECORD}}} #{{session_name}}"
        found = _run(tmux, "display-message", "-p", "-t", pane, fields)
        session, task_id, recorded, name = found.rstrip("\n").split(" ", 3)
        # cdeck's own: Claude's pane, in the tmux session of its Task.
        if not task_id or name != f"task-{task_id}":
            return
        if recorded.partition(":")[0] != state:
            _run(tmux, "set-option", "-t", session, RECORD, f"{state}:{time.time():.6f}")
    finally:
        os.close(turn)


def _run(tmux: str, *args: str) -> str:
    return subprocess.run(
        [tmux, *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=TMUX_TIMEOUT_SECONDS,
        check=True,
    ).stdout


def main(tmux: str) -> None:
    state = state_after(json.load(sys.stdin))
    if state is not None:
        record(tmux, state)


if __name__ == "__main__":
    main(sys.argv[1])
