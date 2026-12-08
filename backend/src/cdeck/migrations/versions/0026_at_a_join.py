"""Let a Run be At a Join, which counts as unfinished.

Revision ID: 0026
Revises: 0025
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _one_unfinished_run_per_task("state IN ('queued', 'running', 'at_gate', 'at_join', 'asking')")


def downgrade() -> None:
    _one_unfinished_run_per_task("state IN ('queued', 'running', 'at_gate', 'asking')")


def _one_unfinished_run_per_task(unfinished: str) -> None:
    op.drop_index("ix_run_one_unfinished_per_task", table_name="run")
    op.create_index(
        "ix_run_one_unfinished_per_task",
        "run",
        ["task_id"],
        unique=True,
        sqlite_where=sa.text(unfinished),
    )
