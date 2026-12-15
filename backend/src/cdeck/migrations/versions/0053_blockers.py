"""Keep blockers: which Tasks of a Project a Task waits on (ADR-0036).

Revision ID: 0053
Revises: 0052
"""

import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "taskblocker",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("task.id"), nullable=False),
        sa.Column("blocker_id", sa.Integer(), sa.ForeignKey("task.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_taskblocker_blocker_id", "taskblocker", ["blocker_id"])
    op.create_index("ix_taskblocker_pair", "taskblocker", ["task_id", "blocker_id"], unique=True)


def downgrade() -> None:
    op.drop_table("taskblocker")
