"""Keep what became of each deferred finding: the Task made of it, or the one that covers it
(ADR-0075).

Revision ID: 0087
Revises: 0086
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0087"
down_revision: str | None = "0086"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "findingtask",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("step_key", sa.String(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("covered", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["task.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_findingtask_run_id", "findingtask", ["run_id"])
    op.create_index("ix_findingtask_task_id", "findingtask", ["task_id"])
    op.create_index(
        "ix_findingtask_finding", "findingtask", ["run_id", "step_key", "number"], unique=True
    )


def downgrade() -> None:
    op.drop_table("findingtask")
