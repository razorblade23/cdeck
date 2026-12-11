"""Give a Task a Track and where it came from: a Run and its reason, or the user and theirs.

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("track", sa.String(), nullable=True))
    op.add_column("task", sa.Column("track_source", sa.String(), nullable=True))
    op.add_column("task", sa.Column("track_run_id", sa.Integer(), nullable=True))
    op.add_column("task", sa.Column("track_reason", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "track_reason")
    op.drop_column("task", "track_run_id")
    op.drop_column("task", "track_source")
    op.drop_column("task", "track")
