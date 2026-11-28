"""Add the close time of the Issue that Sync last acted on for a Linked Task.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("issue_closed_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "issue_closed_at")
