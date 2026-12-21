#!/usr/bin/env python3
"""Add a merged Pull request to CHANGELOG.md, as the newest bullet under "## Unreleased"."""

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", required=True)
    parser.add_argument("--number", required=True, type=int)
    parser.add_argument("--url", required=True)
    parser.add_argument("--file", default="CHANGELOG.md", type=Path)
    args = parser.parse_args()
    old = args.file.read_text(encoding="utf-8")
    new = add_entry(old, args.title, args.number, args.url)
    if new != old:
        args.file.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    main()
