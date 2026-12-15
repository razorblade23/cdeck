"""Keep what copying GitHub's sub-issue and blocked-by links needs (ADR-0036).

Existing Linked Tasks start as not read, so their first Sync after the upgrade copies once.

Revision ID: 0055
Revises: 0054
"""

import sqlalchemy as sa
from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None

FLAGS = ("links_read", "parent_touched", "blockers_touched")


def upgrade() -> None:
    # Added in place, as rebuilding the table would lose its AUTOINCREMENT (0048).
    for flag in FLAGS:
        op.add_column(
            "task", sa.Column(flag, sa.Boolean(), nullable=False, server_default=sa.false())
        )
    op.create_table(
        "pendinglink",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("task.id"), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("other_issue_number", sa.Integer(), nullable=False),
    )
    op.create_index("ix_pendinglink_task_id", "pendinglink", ["task_id"])
    op.create_index(
        "ix_pendinglink_link",
        "pendinglink",
        ["task_id", "kind", "other_issue_number"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("pendinglink")
    for flag in reversed(FLAGS):
        op.drop_column("task", flag)
