"""Record what a Run waiting for a blocker needs to know of a Task in Done: whether you put it
there yourself, when its recorded Pull request was merged and the merge commit's oid, and whether
git found its branch's tip in the default branch (ADR-0040).

Every Task already in Done counts as put there by you, so that nothing old starts holding Runs.

Revision ID: 0064
Revises: 0063
"""

import sqlalchemy as sa
from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "task", sa.Column("done_by_user", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(
        "task",
        sa.Column("branch_in_default", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("task", sa.Column("merged_pull_request_at", sa.DateTime(), nullable=True))
    op.add_column("task", sa.Column("merge_commit", sa.String(), nullable=True))
    op.execute("UPDATE task SET done_by_user = 1 WHERE \"column\" = 'done'")


def downgrade() -> None:
    op.drop_column("task", "merge_commit")
    op.drop_column("task", "merged_pull_request_at")
    op.drop_column("task", "branch_in_default")
    op.drop_column("task", "done_by_user")
