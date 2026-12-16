"""Keep the merged Pull request Sync acted on for a Task, and when the Task last left Done, so a
merge finishes it once.

Revision ID: 0059
Revises: 0058
"""

import sqlalchemy as sa
from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("merged_pull_request_url", sa.String(), nullable=True))
    op.add_column("task", sa.Column("left_done_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "left_done_at")
    op.drop_column("task", "merged_pull_request_url")
