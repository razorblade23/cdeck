"""Task numbers per Project: `task.number`, and `run.dropped_blocker_number` (T-1011).

Every Task that exists keeps its number, which is its id. Both columns are added with a plain
`op.add_column`, so `task` is not rebuilt and keeps AUTOINCREMENT.

Revision ID: 0083
Revises: 0082
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0083"
down_revision: str | None = "0082"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("task", sa.Column("number", sa.Integer(), nullable=True))
    op.execute("UPDATE task SET number = id")
    op.create_index("ix_task_project_number", "task", ["project_id", "number"], unique=True)
    op.add_column("run", sa.Column("dropped_blocker_number", sa.Integer(), nullable=True))
    op.execute("UPDATE run SET dropped_blocker_number = dropped_blocker_id")


def downgrade() -> None:
    op.drop_column("run", "dropped_blocker_number")
    op.drop_index("ix_task_project_number", table_name="task")
    op.drop_column("task", "number")
