#!/usr/bin/env python3
"""Keep CHANGELOG.md: add a merged Pull request under "## Unreleased", or make that a release."""

import argparse
import re
from pathlib import Path

HEADING = "## Unreleased"


def clean_title(title: str) -> str:
    """Drop a leading `T-915: ` and a trailing ` (T-718)`, and put the title on one line."""
    title = " ".join(title.split())
    title = re.sub(r"^T-\d+:\s*", "", title)
    return re.sub(r"\s*\(T-\d+\)$", "", title).strip()


def add_entry(text: str, title: str, number: int, url: str) -> str:
    """Return `text` with the Pull request added; unchanged if it is already there."""
    if f"[#{number}](" in text:
        return text
    bullet = f"- {clean_title(title)} ([#{number}]({url}))"
    lines = text.split("\n")
    if HEADING not in lines:
        at = next((i for i, line in enumerate(lines) if line.startswith("## ")), None)
        if at is None:
            body = text.rstrip("\n")
            return f"{body}\n\n{HEADING}\n\n{bullet}\n" if body else f"{HEADING}\n\n{bullet}\n"
        lines[at:at] = [HEADING, "", bullet, ""]
        return "\n".join(lines)
    head = lines.index(HEADING)
    at = head + 1
    while at < len(lines) and not lines[at].strip():
        at += 1
    has_bullets = at < len(lines) and not lines[at].startswith("## ")
    lines[head + 1 : at] = ["", bullet] if has_bullets else ["", bullet, ""]
    return "\n".join(lines)


def release(text: str, version: str, date: str) -> str:
    """Return `text` with Unreleased renamed to the version, and a new, empty one above it."""
    lines = text.split("\n")
    if any(line.split()[:2] == ["##", version] for line in lines):
        raise ValueError(f"{version} is already in the changelog")
    if HEADING not in lines:
        raise ValueError(f"The changelog has no {HEADING!r}")
    head = lines.index(HEADING)
    following = next((line for line in lines[head + 1 :] if line.strip()), "## ")
    if following.startswith("## "):
        raise ValueError("Nothing is unreleased")
    lines[head : head + 1] = [HEADING, "", f"## {version} - {date}"]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", default="CHANGELOG.md", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="add a merged Pull request")
    add.add_argument("--title", required=True)
    add.add_argument("--number", required=True, type=int)
    add.add_argument("--url", required=True)
    cut = commands.add_parser("release", help="rename Unreleased to a version")
    cut.add_argument("--version", required=True)
    cut.add_argument("--date", required=True)
    args = parser.parse_args()
    old = args.file.read_text(encoding="utf-8")
    if args.command == "add":
        new = add_entry(old, args.title, args.number, args.url)
    else:
        try:
            new = release(old, args.version, args.date)
        except ValueError as error:
            raise SystemExit(str(error)) from None
    if new != old:
        args.file.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    main()
