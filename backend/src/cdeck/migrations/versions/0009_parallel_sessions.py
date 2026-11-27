"""Add the Parallel Sessions switch of a Project, and the Worktree of a Task.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column("parallel_sessions", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("task", sa.Column("worktree_path", sa.String(), nullable=True))
    op.add_column("task", sa.Column("worktree_branch", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "worktree_branch")
    op.drop_column("task", "worktree_path")
    op.drop_column("project", "parallel_sessions")
