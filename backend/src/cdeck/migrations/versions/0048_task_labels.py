"""Keep cdeck's own Labels on a Task, one row each with who set it and when (ADR-0036).

Revision ID: 0048
Revises: 0047
"""

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tasklabel",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("task.id"), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_tasklabel_task_id", "tasklabel", ["task_id"])
    op.create_index("ix_tasklabel_task_key", "tasklabel", ["task_id", "key"], unique=True)


def downgrade() -> None:
    op.drop_table("tasklabel")
