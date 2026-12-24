"""Rehearse Renumber on copies of a cdeck database.

From `backend`: uv run python ../scripts/rehearse_renumber.py /path/to/cdeck.db

The database is opened read-only. Each Project is renumbered on a migrated, temporary copy of its
own, on which unfinished Runs and stopping Agents are first cleared away, as they would refuse it.
The output holds ids and counts, never what is in a row. It exits with 1 if anything differs that
should not: only Task numbers, aliases, the Project's counter and the listed texts may.
"""

import sqlite3
import sys
import tempfile
from contextlib import closing
from functools import partial
from pathlib import Path

from rehearse_migrations import copy_database, migrate, snapshot
from sqlmodel import Session

from cdeck.board import renumbering
from cdeck.board.errors import RuleViolation
from cdeck.db import make_engine

UNFINISHED = ("queued", "running", "at_gate", "at_join", "asking")


class NoSessions:
    """A Session host with nothing live: the copy has no Sessions."""

    def live_sessions(self) -> list:
        return []


def rows(found: dict, table: str) -> dict[tuple, dict]:
    columns, values = found.get(table, ([], []))
    keys = ("project_id", "number") if table == "task_alias" else (columns[0],)
    named = [dict(zip(columns, row, strict=True)) for row in values]
    return {tuple(row[key] for key in keys): row for row in named}


def differences(before: dict, after: dict, project_id: int, plan: renumbering.Plan) -> list[str]:
    """What changed that Renumber should not have, or did not change that it listed."""
    wrong = []
    listed = {("note" if r.place == "note" else "task", r.row_id, r.column) for r in plan.rewrites}
    ids = set(plan.task_ids)
    changed = set()
    for table in sorted(set(before) | set(after)):
        old, new = rows(before, table), rows(after, table)
        if table == "task_alias":
            added = [new[key] for key in set(new) - set(old)]
            expected = set(zip(plan.old_numbers, plan.task_ids, strict=True))
            if {(a["number"], a["task_id"]) for a in added} != expected:
                wrong.append("task_alias: not the old numbers")
            if any(new.get(key) != row for key, row in old.items()):
                wrong.append("task_alias: an earlier alias changed")
            continue
        if table not in ("task", "note", "project"):
            if before.get(table) != after.get(table):
                wrong.append(f"{table}: changed")
            continue
        if set(old) != set(new):
            wrong.append(f"{table}: rows added or gone")
        for key in set(old) & set(new):
            for column, value in old[key].items():
                if new[key][column] == value:
                    continue
                if table == "task" and column == "number" and key[0] in ids:
                    continue
                if table == "project" and column == "next_task_number" and key[0] == project_id:
                    continue
                if (table, key[0], column) in listed:
                    changed.add((table, key[0], column))
                    continue
                wrong.append(f"{table} {key[0]}: {column} changed")
    wrong += [f"{t} {row}: {column} listed, but unchanged" for t, row, column in listed - changed]
    numbers = sorted(r["number"] for r in rows(after, "task").values() if r["id"] in ids)
    if numbers != list(plan.new_numbers):
        wrong.append("task: the numbers are not 1 to n")
    return wrong


def rehearse(source: Path, folder: Path, project_id: int) -> bool:
    """Renumber the Project on a copy of its own; whether only what should differ does."""
    copy = folder / f"project-{project_id}.db"
    copy_database(source, copy)
    migrate(copy)
    with closing(sqlite3.connect(copy)) as db, db:
        db.execute("DELETE FROM stoppingagent")
        marks = ",".join("?" * len(UNFINISHED))
        db.execute(f"UPDATE run SET state = 'cancelled' WHERE state IN ({marks})", UNFINISHED)
    before = snapshot(copy)
    engine = make_engine(f"sqlite:///{copy}")
    try:
        with Session(engine) as session:
            back_up = partial(renumbering.back_up_first, str(copy), folder / "backups", project_id)
            plan, _ = renumbering.renumber(session, NoSessions(), project_id, back_up)
    except RuleViolation as refusal:
        print(f"Project {project_id}: refused ({refusal.reason})")
        return True
    finally:
        engine.dispose()
    wrong = differences(before, snapshot(copy), project_id, plan)
    mentions = sum(len(r.mentions) for r in plan.rewrites)
    print(
        f"Project {project_id}: {len(plan.task_ids)} Tasks, {len(plan.rewrites)} texts, "
        f"{mentions} mentions, {'only what should differs' if not wrong else 'WRONG'}"
    )
    for line in wrong:
        print(f"  {line}")
    return not wrong


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    source = Path(sys.argv[1])
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as db:
        projects = [row[0] for row in db.execute("SELECT id FROM project ORDER BY id")]
    with tempfile.TemporaryDirectory() as folder:
        results = [rehearse(source, Path(folder), project_id) for project_id in projects]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
