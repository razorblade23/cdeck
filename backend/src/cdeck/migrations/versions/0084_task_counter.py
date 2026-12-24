"""Each Project counts its Tasks' numbers itself: `project.next_task_number` (T-1011).

A Project that exists starts above the highest id cdeck ever gave a Task, which is above every
number given so far: a number was a Task's id until now, and the database can't tell which Project
a deleted one was in. A Project made later starts at 1.

Revision ID: 0084
Revises: 0083
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0084"
down_revision: str | None = "0083"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column("next_task_number", sa.Integer(), nullable=False, server_default="1"),
    )
    op.execute(
        "UPDATE project SET next_task_number = 1 + coalesce("
        "(SELECT seq FROM sqlite_sequence WHERE name = 'task'), 0)"
    )


def downgrade() -> None:
    op.drop_column("project", "next_task_number")
