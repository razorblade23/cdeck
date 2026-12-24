#!/usr/bin/env python3
"""Prints one line of the coverage report's job summary (.github/workflows/coverage.yml).

The test groups leave `<group>.coverage` (coverage.py's file, or a directory of Node's) and
`<group>.status` (the tests' exit status) in the data directory once their tests have run to the
end. A group without both is missing. With a group missing or not passed, or with no report, the
line says so and the exit status is 1: a partial figure must never pass for a whole one.

The report is `coverage json`'s or c8's `json-summary`. c8's gives lines only: it counts a file
that no test loads as a single branch, so its branch figure means nothing.
"""

import argparse
import json
import sys
from pathlib import Path


def has_data(path: Path) -> bool:
    return path.is_file() or (path.is_dir() and any(path.iterdir()))


def figure(report: Path) -> str:
    data = json.loads(report.read_text())
    if "total" in data:  # c8
        lines = data["total"]["lines"]
        return f"{lines['pct']}% of lines covered ({lines['covered']} of {lines['total']})"
    totals = data["totals"]
    return (
        f"{totals['percent_covered_display']}% with branches measured "
        f"({totals['covered_branches']} of {totals['num_branches']} branches covered)"
    )


def summary_line(name: str, data: Path, report: Path, groups: list[str]) -> tuple[str, bool]:
    """The line, and whether the figure is whole."""
    missing, failed = [], []
    for group in groups:
        status = data / f"{group}.status"
        if not (status.is_file() and has_data(data / f"{group}.coverage")):
            missing.append(group)
        elif status.read_text().strip() != "0":
            failed.append(group)
    problems = []
    if missing:
        problems.append(f"no data from the {' and '.join(missing)} tests")
    if failed:
        problems.append(f"the {' and '.join(failed)} tests did not pass")
    reasons = "; ".join(problems)

    if not report.is_file():
        reasons = reasons or "the report could not be made"
        return f"- **{name}**: no figure. **{reasons[0].upper()}{reasons[1:]}.**", False
    line = f"- **{name}**: {figure(report)}"
    if reasons:
        line += f". **Partial figure: {reasons}.**"
    return line, not reasons


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="what the line is about")
    parser.add_argument("--data", type=Path, required=True, help="the groups' files")
    parser.add_argument(
        "--report", type=Path, required=True, help="`coverage json`'s output or c8's `json-summary`"
    )
    parser.add_argument("--group", action="append", required=True, dest="groups")
    arguments = parser.parse_args(argv)
    line, whole = summary_line(arguments.name, arguments.data, arguments.report, arguments.groups)
    print(line)
    return 0 if whole else 1


if __name__ == "__main__":
    sys.exit(main())
