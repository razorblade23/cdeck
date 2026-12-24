"""One of the Codex adapter's programs that run inside a Session: the hook cdeck gives its `codex`,
which records the Session state and the conversation on the Agent's tmux pane (ADR-0005), through
`cdeck.agents.reporting`.

Codex runs this file as a program, with cdeck's interpreter, for each event it names, with the
event as JSON on standard input and waits for it. So it imports only the standard library and that
module, and little of them.

Each event also brings the Session's usage up to date, from the last `token_count` of the
conversation file the event names (`transcript_path`), so the figures change only at events.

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
    import reporting  # ty: ignore[import-not-found]  # the path is added above, at run time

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


# How much of the end of the conversation file is read for its last `token_count`, at first, and
# at most: the file grows without end, and a figure is not worth reading all of it for.
TAIL_BYTES = 64 * 1024
MAX_TAIL_BYTES = 8 * 1024 * 1024


def last_token_count(path: object) -> dict | None:
    """The payload of the last `token_count` event the conversation file records (its `info` and
    `rate_limits`); None where there is none, or the file can't be read. Only the end of the file
    is read, more of it where the last lines are long, up to `MAX_TAIL_BYTES`.
    """
    if not isinstance(path, str) or not path:
        return None
    try:
        with open(path, "rb") as file:
            size = file.seek(0, os.SEEK_END)
            length = TAIL_BYTES
            while True:
                start = max(0, size - length)
                file.seek(start)
                lines = file.read(size - start).split(b"\n")
                if start > 0:
                    lines = lines[1:]  # the first may be half a line
                for line in reversed(lines):
                    if b"token_count" in line and (found := _token_count_of(line)) is not None:
                        return found
                if start == 0 or length >= MAX_TAIL_BYTES:
                    return None
                length = min(length * 4, MAX_TAIL_BYTES)
    except (OSError, ValueError, MemoryError):
        return None


def _token_count_of(line: bytes) -> dict | None:
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        return None
    payload = record.get("payload") if isinstance(record, dict) else None
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    return payload


def context_of(token_count: dict) -> int | None:
    """The percentage of the context window the last model call filled, in whole percent; None
    if the `token_count` doesn't tell it.
    """
    info = token_count.get("info")
    if not isinstance(info, dict):
        return None
    last = info.get("last_token_usage")
    used = last.get("total_tokens") if isinstance(last, dict) else None
    window = info.get("model_context_window")
    if isinstance(used, bool) or not isinstance(used, int | float):
        return None
    if isinstance(window, bool) or not isinstance(window, int | float):
        return None
    if used < 0 or window <= 0:
        return None
    percentage = reporting.number_up_to(used / window * 100, reporting.MAX_PERCENTAGE)
    return None if percentage is None else reporting.whole_percentage(percentage)


# The windows of `rate_limits` by the names a `UsageRecord` gives them: Codex's primary window is
# the 5-hour one and its secondary the weekly one.
LIMIT_WINDOWS = (("primary", "five_hour"), ("secondary", "seven_day"))


def limits_of(token_count: dict, before: reporting.UsageRecord | None, now: float) -> dict:
    """The plan limit windows of the `token_count`, as a `UsageRecord` holds them. A window it
    lacks, or one it only repeats, stays as the record had it.
    """
    given = token_count.get("rate_limits")
    found = {}
    for given_name, name in LIMIT_WINDOWS:
        last = before[name] if before else None
        window = given.get(given_name) if isinstance(given, dict) else None
        limit = _limit(window, now)
        repeated = last and limit and {**limit, "reported_at": last["reported_at"]} == last
        found[name] = last if limit is None or repeated else limit
    return found


def _limit(window: object, now: float) -> reporting.LimitRecord | None:
    if not isinstance(window, dict):
        return None
    used = reporting.number_up_to(window.get("used_percent"), reporting.MAX_PERCENTAGE)
    resets_at = reporting.number_up_to(window.get("resets_at"), reporting.MAX_TIME)  # epoch seconds
    if used is None or resets_at is None:
        return None
    return reporting.LimitRecord(
        used=reporting.whole_percentage(used), resets_at=resets_at, reported_at=now
    )


def usage_after(
    before: reporting.UsageRecord | None, event: dict, now: float | None = None
) -> reporting.UsageRecord | None:
    """The Session's usage once the event is reported: the context use and the plan limits from
    the conversation file, and the model the event names. What is not found stays as it was; None
    if there is nothing new to record.
    """
    token_count = last_token_count(event.get("transcript_path"))
    if token_count is None:
        return None
    context = context_of(token_count)
    limits = limits_of(token_count, before, time.time() if now is None else now)
    if context is None and limits == {n: before[n] if before else None for _, n in LIMIT_WINDOWS}:
        return None
    after = reporting.UsageRecord(
        context=context if context is not None else (before["context"] if before else None),
        five_hour=limits["five_hour"],
        seven_day=limits["seven_day"],
        model=reporting.model_name(event.get("model")) or (before["model"] if before else None),
    )
    return after if after != before else None


def record_event(tmux: str, event: dict) -> None:
    """Bring the Session state and the conversation on the tmux pane this runs in up to date with
    the event, if it is the Agent's pane of one of cdeck's Sessions. The state's time stays unless
    the state changes.
    """
    now, conversation = state_after(event), conversation_of(event)
    if now is None:
        return
    with reporting.own_pane(tmux, reporting.STATE, reporting.USAGE) as found:
        if found is None:
            return
        pane, [state, usage] = found
        shown = reporting.decode_state(state)
        changes = {}
        if shown is None or shown[0] != now:
            changes[reporting.STATE] = reporting.encode_state(now, time.time())
        if conversation is not None:
            changes[reporting.CONVERSATION] = conversation
        if (recorded := usage_after(reporting.decode_usage(usage), event)) is not None:
            changes[reporting.USAGE] = reporting.encode_usage(recorded)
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
