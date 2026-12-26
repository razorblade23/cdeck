"""Shows a recorded Session of Claude Code in the Terminal it runs in, for fake-claude: the screen
as it was recorded, and what the Session reported to cdeck, through the hook and status line
commands cdeck gives every `claude`.

Which recording, and where in it to be, is in `replay/<Task id>.json`, written by make.mjs and
read again whenever it changes:

    {"recording": "/path.json", "to": "ready", "from": 12.5, "speed": 20}

`to` is a second of the recording, `end`, or a Session state: shortly after it was last reached.
Without a `speed` the replay jumps there. With one it plays there from `from`, or from where it is.
"""

import json
import os
import re
import select
import signal
import subprocess
import sys
import time
import tty

AFTER_STATE = 1.5  # seconds, for the screen to have followed the state
# Two characters of Claude Code's that the common fonts lack, as others that look much the same.
DRAWN = str.maketrans("⎿⏸", "└‖")
MOST_IDLE = 1.0  # seconds of the recording in which nothing happens that are played


class Session:
    def __init__(self, argv):
        settings = json.loads(argv[argv.index("--settings") + 1])
        self.hook = settings["hooks"]["Stop"][0]["hooks"][0]["command"]
        self.status_line = settings["statusLine"]["command"]
        self.id = argv[argv.index("--session-id") + 1]
        self.prompt = next((word for word in argv if word.startswith("Task: ")), "")
        self.finished = set()
        self.report("SessionStart", source="startup")

    def _run(self, command, data):
        text = json.dumps(data)
        subprocess.run(["sh", "-c", command], input=text, text=True, stdout=subprocess.DEVNULL)

    def report(self, event, **more):
        self._run(self.hook, {"hook_event_name": event, "session_id": self.id, **more})

    def state(self, state, reply):
        if state == "working":
            self.report("UserPromptSubmit", prompt=self.prompt)
        elif state == "needs_input":
            self.report("PermissionRequest", tool_name="Bash")
        else:
            self.report("Stop", last_assistant_message=reply)

    def usage(self, context, model):
        window = {"used_percentage": context, "current_usage": {"input_tokens": 1}}
        self._run(self.status_line, {"model": {"display_name": model}, "context_window": window})

    def finish(self, task):
        if task not in self.finished:
            self.finished.add(task)
            subprocess.run(["cdeck", "task", "finish", task], stdout=subprocess.DEVNULL)


class Screen:
    """What the recording shows at one moment."""

    def __init__(self, recording):
        self.lines = [line.translate(DRAWN) for line in recording["lines"]]
        self.rows = {}
        self.cursor = None

    def change(self, rows, cursor):
        self.rows.update(rows)
        self.cursor = cursor
        self.draw(rows)

    def draw(self, rows=None):
        out = "\x1b[?25l"
        if rows is None:
            out += "\x1b[2J"
            rows = self.rows
        for row, line in rows.items():
            out += f"\x1b[{int(row) + 1};1H\x1b[0m\x1b[K{self.lines[line]}\x1b[0m"
        if self.cursor:
            column, row = self.cursor
            out += f"\x1b[{row + 1};{column + 1}H\x1b[?25h"
        sys.stdout.write(out)
        sys.stdout.flush()


def place(recording, to):
    """The second of the recording that `to` names."""
    events = recording["events"]
    if isinstance(to, (int, float)):
        return to
    if to == "end":
        return events[-1][0]
    states = [event for event in events if event[1] == "state"]
    last = max(i for i, event in enumerate(states) if event[2] == to)
    after = states[last][0] + AFTER_STATE
    return min(after, states[last + 1][0] - 0.1) if last + 1 < len(states) else after


def show(session, wanted, stop):
    """Bring the Terminal where `wanted` says, and return the screen. `stop` tells of a new wish."""
    with open(wanted["recording"]) as file:
        recording = json.load(file)
    end = place(recording, wanted["to"])
    speed = wanted.get("speed")
    begin = wanted.get("from", 0) if speed else end
    screen = Screen(recording)
    events = [event for event in recording["events"] if event[0] <= end]
    before = [event for event in events if event[0] <= begin]
    # Jumped over: the screen and the reports as they are at the end of it.
    rows, cursor, reported = {}, None, {}
    for _, kind, *what in before:
        if kind == "screen":
            rows.update(what[0])
            cursor = what[1]
        elif kind == "finish":
            session.finish(what[0])
        else:
            reported[kind] = what
    screen.draw()
    screen.change(rows, cursor)
    title(*reported.get("title", ["Claude Code"]))
    if "usage" in reported:
        session.usage(*reported["usage"])
    if "state" in reported:
        session.state(*reported["state"])
    at = begin
    for second, kind, *what in events[len(before) :]:
        wait = min(second - at, MOST_IDLE) / speed
        at = second
        if wait > 0.002:
            time.sleep(wait)
        if stop():
            break
        if kind == "screen":
            screen.change(*what)
        elif kind == "title":
            title(*what)
        else:
            getattr(session, kind)(*what)
    return screen


def title(text):
    sys.stdout.write(f"\x1b]2;{text}\x07")


def main(argv, here):
    tty.setraw(sys.stdin)
    sys.stdout.write("\x1b[?1049h")
    session = Session(argv)
    file = os.path.join(here, "../replay", os.environ["CDECK_SESSION_TASK"] + ".json")

    def changed():
        try:
            return os.stat(file).st_mtime_ns
        except FileNotFoundError:
            return None

    screen, seen = None, None
    resized = []
    signal.signal(signal.SIGWINCH, lambda *_: resized.append(1))
    while True:
        now = changed()
        if now and now != seen:
            with open(file) as wanted:
                text = wanted.read()
            seen = now
            screen = show(session, json.loads(text), lambda seen=now: changed() != seen)
        if resized and screen:
            resized.clear()
            screen.draw()
        try:
            if select.select([sys.stdin], [], [], 0.05)[0]:
                typed = os.read(0, 1024)
                if not typed or re.fullmatch(b"\x03+", typed):
                    sys.exit()
        except InterruptedError:
            pass
