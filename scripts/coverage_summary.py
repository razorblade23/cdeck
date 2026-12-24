#!/usr/bin/env python3
"""Prints one line of the coverage report's job summary (.github/workflows/coverage.yml).

The test groups leave `<group>.coverage` and `<group>.status` (pytest's exit status) in the data
directory once their tests have run to the end. A group without both is missing. With a group
missing or not passed, or with no report, the line says so and the exit status is 1: a partial
figure must never pass for a whole one.
"""

import argparse
import json
import sys
from pathlib import Path


def summary_line(name: str, data: Path, report: Path, groups: list[str]) -> tuple[str, bool]:
    """The line, and whether the figure is whole."""
    missing, failed = [], []
    for group in groups:
        status = data / f"{group}.status"
        if not (status.is_file() and (data / f"{group}.coverage").is_file()):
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
    totals = json.loads(report.read_text())["totals"]
    line = (
        f"- **{name}**: {totals['percent_covered_display']}% with branches measured "
        f"({totals['covered_branches']} of {totals['num_branches']} branches covered)"
    )
    if reasons:
        line += f". **Partial figure: {reasons}.**"
    return line, not reasons


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="what the line is about")
    parser.add_argument("--data", type=Path, required=True, help="the groups' files")
    parser.add_argument("--report", type=Path, required=True, help="`coverage json`'s output")
    parser.add_argument("--group", action="append", required=True, dest="groups")
    arguments = parser.parse_args(argv)
    line, whole = summary_line(arguments.name, arguments.data, arguments.report, arguments.groups)
    print(line)
    return 0 if whole else 1


if __name__ == "__main__":
    sys.exit(main())
