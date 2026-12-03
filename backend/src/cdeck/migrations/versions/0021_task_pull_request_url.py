"""Keep the link to a Task's Pull request, as a cache of what GitHub shows.

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("pull_request_url", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "pull_request_url")
