"""The numbers Tasks had before their Project was renumbered: `task_alias` (T-1017).

Revision ID: 0085
Revises: 0084
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0085"
down_revision: str | None = "0084"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_alias",
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("project.id"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("task.id"), nullable=True),
        sa.PrimaryKeyConstraint("project_id", "number"),
    )
    op.create_index("ix_task_alias_task_id", "task_alias", ["task_id"])


def downgrade() -> None:
    op.drop_table("task_alias")
