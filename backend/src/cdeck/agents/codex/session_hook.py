"""One of the Codex adapter's programs that run inside a Session: the hook cdeck gives its `codex`,
which records the Session state and the conversation on the Agent's tmux pane (ADR-0005), through
`cdeck.agents.reporting`.

Codex runs this file as a program, with cdeck's interpreter, for each event it names, with the
event as JSON on standard input and waits for it. So it imports only the standard library and that
module, and little of them.

What Codex reports is less than Claude Code does: no subagents, no failed turns, and a turn the
user interrupts ends with `Interrupt` and no `Stop`. `SessionStart` comes only with the first
prompt of the process, right before `UserPromptSubmit`, so it adds nothing and is not hooked.
"""

import contextlib
import json
import os
import sys
import time

if __package__:
    from cdeck.agents import reporting
else:  # run by path, as a Session does, with nothing of cdeck's to be found
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import reporting

# Codex's events that say something of the Session, by the names it gives them.
PROMPT_SUBMITTED = "UserPromptSubmit"
PERMISSION_ASKED = "PermissionRequest"  # an approval prompt
TOOL_STARTED = "PreToolUse"
TOOL_ENDED = "PostToolUse"
TURN_ENDED = "Stop"  # Codex's name for it: nothing to do with Stop, which ends a Session
TURN_INTERRUPTED = "Interrupt"  # the user pressed Esc; no `Stop` follows
EVENTS = (
    PROMPT_SUBMITTED,
    PERMISSION_ASKED,
    TOOL_STARTED,
    TOOL_ENDED,
    TURN_ENDED,
    TURN_INTERRUPTED,
)

# The state each event puts the Session in. A tool being run means the approval, if one was
# asked, was given.
STATES: dict[str, reporting.SessionState] = {
    PROMPT_SUBMITTED: "working",
    PERMISSION_ASKED: "needs_input",
    TOOL_STARTED: "working",
    TOOL_ENDED: "working",
    TURN_ENDED: "ready",
    TURN_INTERRUPTED: "ready",
}


def state_after(event: dict) -> reporting.SessionState | None:
    """The Session state the event puts the Session in; None if it says nothing of it."""
    name = event.get("hook_event_name")
    return STATES.get(name) if isinstance(name, str) else None


def conversation_of(event: dict) -> str | None:
    """The id of the conversation a prompt was sent in, if the event is one."""
    id = event.get("session_id")
    if event.get("hook_event_name") != PROMPT_SUBMITTED or not isinstance(id, str):
        return None
    return id if id and id.isprintable() and not any(c.isspace() for c in id) else None


def record_event(tmux: str, event: dict) -> None:
    """Bring the Session state and the conversation on the tmux pane this runs in up to date with
    the event, if it is the Agent's pane of one of cdeck's Sessions. The state's time stays unless
    the state changes.
    """
    now, conversation = state_after(event), conversation_of(event)
    if now is None:
        return
    with reporting.own_pane(tmux, reporting.STATE) as found:
        if found is None:
            return
        pane, [state] = found
        shown = reporting.decode_state(state)
        changes = {}
        if shown is None or shown[0] != now:
            changes[reporting.STATE] = reporting.encode_state(now, time.time())
        if conversation is not None:
            changes[reporting.CONVERSATION] = conversation
        if changes:
            reporting.set_options(tmux, pane, changes)


def save_exchange(destination: reporting.ExchangeDestination, event: dict) -> None:
    """Save what the event tells of an exchange: a prompt as it is sent, and the exchange once
    its turn has finished with a reply, in place of the one before. Nothing else touches what is
    saved, so an interrupted turn, which has no `Stop`, leaves the exchange before it.
    """
    name = event.get("hook_event_name")
    if name == PROMPT_SUBMITTED:
        prompt = event.get("prompt")
        reporting.save_prompt(destination, prompt if isinstance(prompt, str) else "")
    elif name == TURN_ENDED:
        reply = event.get("last_assistant_message")
        reporting.save_exchange(destination, reply if isinstance(reply, str) else None)


def main(tmux: str, *saving: str) -> None:
    """Report the event on standard input. `saving` is a `reporting.ExchangeDestination`, as
    text. Whatever goes wrong, Codex is told of none of it.
    """
    with contextlib.suppress(Exception):
        event = json.load(sys.stdin)
        try:
            if saving:
                directory, key, task_id, launched_at = saving
                destination = reporting.ExchangeDestination(
                    directory, key, int(task_id), float(launched_at)
                )
                save_exchange(destination, event)  # first: it is to be saved even if tmux has gone
        finally:
            record_event(tmux, event)


# The arguments are the path of tmux, then a `reporting.ExchangeDestination`.
if __name__ == "__main__":
    main(*sys.argv[1:])
    sys.exit(0)
