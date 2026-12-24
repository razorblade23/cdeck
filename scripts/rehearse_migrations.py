"""Rehearse the migrations on a copy of a cdeck database.

From `backend`: uv run python ../scripts/rehearse_migrations.py /path/to/cdeck.db

The database is opened read-only and only a temporary copy of it is migrated. The output
holds table names, column names and counts, never what is in a row. It exits with 1 if a
row changed or a table or column is gone.
"""

import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config

from cdeck.db import MIGRATIONS_DIR, make_engine


def copy_database(source: Path, target: Path) -> None:
    with (
        closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as live,
        closing(sqlite3.connect(target)) as copy,
    ):
        live.backup(copy)


def snapshot(path: Path) -> dict[str, tuple[list[str], list[tuple]]]:
    with closing(sqlite3.connect(path)) as db:
        tables = db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        found = {}
        for (table,) in tables:
            cursor = db.execute(f'SELECT * FROM "{table}"')
            found[table] = ([column[0] for column in cursor.description], cursor.fetchall())
    return found


def migrate(path: Path) -> None:
    engine = make_engine(f"sqlite:///{path}")
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy.db"
        copy_database(Path(sys.argv[1]), copy)
        before = snapshot(copy)
        migrate(copy)
        after = snapshot(copy)

    version_before = before.pop("alembic_version")[1][0][0]
    version_after = after.pop("alembic_version")[1][0][0]
    print(f"migration {version_before} -> {version_after}")
    gone = sorted(set(before) - set(after))
    print(f"tables gone: {gone}, new: {sorted(set(after) - set(before) - {'alembic_version'})}")

    changed = list(gone)
    for table, (columns, rows) in sorted(before.items()):
        if table not in after:
            continue
        new_columns, new_rows = after[table]
        missing = [column for column in columns if column not in new_columns]
        kept = [new_columns.index(column) for column in columns if column in new_columns]
        same = not missing and sorted(map(repr, rows)) == sorted(
            repr(tuple(row[i] for i in kept)) for row in new_rows
        )
        added = [column for column in new_columns if column not in columns]
        print(
            f"{table}: {len(rows)} -> {len(new_rows)} rows, {'same' if same else 'CHANGED'}"
            + (f", added {added}" if added else "")
            + (f", missing {missing}" if missing else "")
        )
        if not same:
            changed.append(table)

    print(f"CHANGED: {changed}" if changed else "Every row is the same.")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
