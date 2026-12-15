"""Make a Task's id a permanent number: SQLite's AUTOINCREMENT never gives out an id again, where
without it the id of the newest Task deleted is given to the next. The table is rebuilt for that,
and the sequence starts above every Task id the rest of the database still names (the Runs, the
stopping Agents, the Trigger records and the Attempts' busy Tasks of Tasks deleted earlier), as
the database knows no other trace of a deleted Task.

Revision ID: 0048
Revises: 0047
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

# Where other tables keep a Task's id, by table and column.
_REFERENCES = (
    ("run", "task_id"),
    ("stoppingagent", "task_id"),
    ("triggerfiring", "task_id"),
    ("triggernote", "task_id"),
)


def _rebuild(*, autoincrement: bool) -> None:
    # cdeck does not enforce foreign keys, so nothing cascades or is refused while the old table
    # is dropped. Where a connection does enforce them, they are off for the rebuild, as dropping
    # a table that other rows name would otherwise fail. SQLite ignores the switch once a
    # transaction has written, so this is no promise for such a connection, and the switch is put
    # back only if it can be.
    connection = op.get_bind()
    enforced = connection.exec_driver_sql("PRAGMA foreign_keys").scalar()
    if enforced:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    with op.batch_alter_table(
        "task", recreate="always", table_kwargs={"sqlite_autoincrement": autoincrement}
    ):
        pass
    if enforced:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")


def _highest_id_named_elsewhere() -> int:
    connection = op.get_bind()
    highest = 0
    for table, column in _REFERENCES:
        found = connection.exec_driver_sql(f"SELECT MAX({column}) FROM {table}").scalar()
        highest = max(highest, found or 0)
    for (busy,) in connection.exec_driver_sql(
        "SELECT busy_tasks_before FROM attempt WHERE busy_tasks_before IS NOT NULL"
    ):
        ids = json.loads(busy) if isinstance(busy, str) else busy
        highest = max([highest, *(i for i in ids or [] if isinstance(i, int))])
    return highest


def upgrade() -> None:
    _rebuild(autoincrement=True)
    connection = op.get_bind()
    seed = max(
        connection.exec_driver_sql("SELECT COALESCE(MAX(id), 0) FROM task").scalar(),
        _highest_id_named_elsewhere(),
    )
    connection.execute(sa.text("DELETE FROM sqlite_sequence WHERE name = 'task'"))
    if seed:
        connection.execute(
            sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES ('task', :seed)"),
            {"seed": seed},
        )


def downgrade() -> None:
    _rebuild(autoincrement=False)
