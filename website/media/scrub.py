#!/usr/bin/env python3
"""Turns the raw recordings of record.sh into recordings/, and refuses any with something personal.

    python3 website/media/scrub.py DIRECTORY [WORD ...]

Paths of this machine become what they would be in a home, padded to the same width so that nothing
on the screen moves. Then every screen is read as a person would see it, with the escape codes gone
and wrapped text joined, as well as the bytes of the file. Looked for are your user, host and git
names, your Claude Code plugins, skills and MCP servers, addresses, tokens and ids, and each WORD:
give it what it can't know, such as the name and organisation of your Claude account.
"""

import json
import os
import pathlib
import re
import socket
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
LINK = re.compile(r"\x1b\]8;.*?(?:\x07|\x1b\\)")
SGR = re.compile(r"\x1b\[([\d;:]*)m")
ESCAPE = re.compile(r"\x1b(?:\[[\d;:?]*[a-zA-Z]|\].*?(?:\x07|\x1b\\)|[()].)")
WORKTREE = re.compile(r"/[^\s'\"]*?/cdeck-preview\.\w+/data/cdeck/worktrees/")
REPOSITORY = re.compile(r"/[^\s'\"]*?/rec\.\w+/home/")
GAP = r"(?:\x1b\[[\d;]*m| )*"  # between two words, which may each have their own colour
PLAN = re.compile(rf"{GAP}·{GAP}Claude{GAP}(?:Max|Pro|Team|Enterprise)\b")
THINNEST = 0.25  # seconds between two changes of the screen that are kept
# What only that Step's prompt says (samples/workflows/plan-build-check.yaml).
RUN_PROMPTS = {
    "plan": "write a plan for it",
    "build": "Carry out this plan, run the tests",
    "review": "Review the last commit on this branch",
}
PERSONAL = {
    "an address": r"[\w.+-]+@(?!anthropic\.com|pantry\.invalid)[\w-]+\.\w+",
    "a token": r"sk-[\w-]{8,}|gh[opsu]_\w+|eyJ[\w-]{10,}",
    "a session id": r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    "a path of this machine": r"/tmp/|/home/|/var/|/Users/|/root/|cdeck-preview|rec\.\w{6}",
    "an account": r"Welcome back|\bClaude (Max|Pro|Team|Enterprise)\b|Organi[sz]ation|API Usage",
    "a plan limit": r"\d+% (used|left|of your)|weekly limit|5-hour limit",
}


def rename(text, widen=True):
    """The text with paths of the throwaway as they would be in a home, at the same width."""
    for pattern, home in ((WORKTREE, "~/.local/share/cdeck/worktrees/"), (REPOSITORY, "~/")):
        while found := pattern.search(text):
            rest = re.match(r"[^\s'\"\x1b]*", text[found.end() :]).group()
            after = found.end() + len(rest)
            pad = " " * max(0, len(found.group()) - len(home)) if widen else ""
            text = text[: found.start()] + home + rest + pad + text[after:]
    # The plan of the account, in the banner.
    return PLAN.sub(lambda found: " " * len(ESCAPE.sub("", found.group())), text)


def after(held, codes):
    """The colours and styles in force after an SGR sequence, as `{what: code}`."""
    held = dict(held)
    words = codes.replace(":", ";").split(";") if codes else ["0"]
    while words:
        word = words.pop(0) or "0"
        number = int(word)
        if number == 0:
            held = {}
        elif number in (38, 48):
            size = 4 if words[0] == "2" else 2
            held[number] = ";".join([word, *words[:size]])
            words = words[size:]
        elif 30 <= number <= 37 or 90 <= number <= 97:
            held[38] = word
        elif 40 <= number <= 47 or 100 <= number <= 107:
            held[48] = word
        elif number in (39, 49):
            held.pop(number - 1, None)
        elif number == 22:
            held.pop(1, None), held.pop(2, None)
        elif 23 <= number <= 29:
            held.pop(number - 20, None)
        else:
            held[number] = word
    return held


def alone(lines):
    """The lines of a screen, each with the colours it takes from the one above: tmux writes a
    colour only where it changes. And each colour written once, just before what it colours."""
    held, out = {}, []
    for line in lines:
        filled, written = "", {}
        for i, part in enumerate(SGR.split(LINK.sub("", line))):
            if i % 2:
                held = after(held, part)
            elif part:
                if held != written:
                    more = {k: v for k, v in held.items() if written.get(k) != v}
                    fresh = [] if written.keys() <= held.keys() else ["0"]
                    codes = [*fresh, *(held if fresh else more).values()]
                    filled += f"\x1b[{';'.join(codes)}m"
                    written = held
                filled += part
        # Blanks at the end that show nothing.
        if not held.keys() & {4, 7, 48}:
            filled = filled.rstrip(" ")
        out.append(rename(filled))
    return out


def convert(raw):
    table = {}

    def number(line):
        return table.setdefault(line, len(table))

    screen, shown = {}, {}
    cursor, last, before, pending = None, -1.0, 0.0, False
    events = []

    def draw(at):
        nonlocal shown, last, pending
        rows = [screen.get(row, "") for row in range(max(screen) + 1)]
        now = dict(enumerate(alone(rows)))
        changed = {row: number(line) for row, line in now.items() if shown.get(row) != line}
        if changed:
            events.append([at, "screen", changed, cursor])
        shown, last, pending = now, at, False

    for at, kind, *what in raw["events"]:
        if kind == "screen":
            if pending and at - last >= THINNEST:
                draw(before)
            screen.update({int(row): line for row, line in what[0].items()})
            cursor, pending, before = what[1], True, at
        else:
            if pending:
                draw(before)
            if kind == "title":
                what = [rename(what[0])]
            events.append([at, kind, *what])
    if pending:
        draw(before)
    events.sort(key=lambda event: event[0])
    made = {"columns": raw["columns"], "rows": raw["rows"]}
    if raw.get("handoff"):
        made["handoff"] = raw["handoff"]
    return made | {"lines": list(table), "events": events}


def run_of(directory, run):
    """What the stand-in `claude` does for the recorded Run, an entry for each of its Agent steps:
    what the Agent said and used, its output, and the files it committed.
    """
    agents = []

    def home(text):
        return rename(text, widen=False)

    for number, step in enumerate(run["steps"], start=1):
        if step["type"] != "agent":
            continue
        [log] = pathlib.Path(directory).glob(f"**/runs/*/step-{number}-attempt-1-*/raw.jsonl")
        events = [json.loads(line) for line in log.read_text().splitlines()]
        blocks = [
            b for e in events if e.get("type") == "assistant" for b in e["message"]["content"]
        ]
        says = []
        for block in blocks:
            if block["type"] == "text":
                says.append(home(block["text"]))
            elif block["type"] == "tool_use" and block["name"] != "StructuredOutput":
                shown = {
                    k: home(v) for k, v in block["input"].items() if k in ("command", "file_path")
                }
                says.append([block["name"], shown])
        attempt = step["attempts"][-1]
        entry = {"match": [RUN_PROMPTS[step["key"]]], "says": says, "output": step["output"]}
        entry |= {
            "turns": attempt["turns"],
            "usd": attempt["cost_usd"],
            "ms": attempt["duration_ms"],
        }
        if step["key"] == "build":
            entry["commit"] = run["files"]
        agents.append(entry)
    return {"agents": agents}


def written(recording):
    """JSON with one line of the screen, and one event, on a line of the file."""
    head = {k: v for k, v in recording.items() if k not in ("lines", "events")}

    def dump(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    parts = [f"{dump(name)}: {dump(value)}" for name, value in head.items()]
    for name in ("lines", "events"):
        parts.append(f'"{name}": [\n' + ",\n".join(map(dump, recording[name])) + "\n]")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def words():
    """What is yours on this machine, as far as it can be told."""

    def git(key):
        return subprocess.run(["git", "config", key], capture_output=True, text=True).stdout

    found = {os.environ.get("USER", ""), socket.gethostname(), git("user.name").strip()}
    found |= {git("user.email").strip(), os.path.expanduser("~")}
    claude = pathlib.Path.home() / ".claude"
    try:
        settings = json.loads((claude / "settings.json").read_text())
        found |= {name.split("@")[0] for name in settings.get("enabledPlugins", {})}
    except (OSError, ValueError):
        pass
    if (claude / "skills").is_dir():
        found |= {path.name for path in (claude / "skills").iterdir()}
    return {word for word in found if len(word) > 3}


def screens(recording):
    """What each moment shows, as plain text."""
    rows = {}
    for _, kind, *what in recording["events"]:
        if kind == "screen":
            rows.update({int(row): recording["lines"][line] for row, line in what[0].items()})
            yield "\n".join(ESCAPE.sub("", rows[row]).rstrip() for row in sorted(rows))
        elif kind != "usage":
            yield " ".join(map(str, what))
    yield recording.get("handoff", "")


def problems(text, seen, yours):
    """What is personal in the bytes of a file, or on one of its screens."""
    found = set()
    # Also with every break and border taken out, for what is wrapped over two lines.
    joined = {re.sub(r"[\s│╌─╭╮╰╯⎿|]+", "", screen) for screen in seen}
    for name, texts in (
        ("bytes", [text, ESCAPE.sub("", text)]),
        ("screen", seen),
        ("wrapped", joined),
    ):
        for one in texts:
            for what, pattern in PERSONAL.items():
                if name == "wrapped" and what in ("an address", "a plan limit"):
                    continue
                if match := re.search(pattern, one):
                    found.add(f"{what} ({name}): {match.group()!r}")
            for word in yours:
                if word.lower() in one.lower() or re.sub(r"\s", "", word).lower() in one.lower():
                    found.add(f"{word!r} ({name})")
    return found


def main(directory, *more):
    yours = words() | set(more)
    failed = False
    for path in sorted(pathlib.Path(directory).glob("*.json")):
        raw = json.loads(path.read_text())
        if "steps" in raw:
            text = json.dumps(run_of(directory, raw), indent=1, ensure_ascii=False) + "\n"
            seen = {text}
        else:
            recording = convert(raw)
            text = written(recording)
            seen = set(screens(recording))
        found = problems(text, seen, yours)
        for problem in sorted(found):
            print(f"{path.stem}: {problem}")
        if found:
            failed = True
            continue
        (HERE / "recordings" / path.name).write_text(text)
        print(f"{path.stem}: {len(text) // 1000} kB, {len(seen)} different screens looked at")
    sys.exit(failed)


if __name__ == "__main__":
    main(*sys.argv[1:])
