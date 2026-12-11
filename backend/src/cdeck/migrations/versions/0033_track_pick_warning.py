"""Let a Project hold a warning for a pick emptied by a renamed or deleted Workflow file.

Revision ID: 0033
Revises: 0032
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("project", sa.Column("track_pick_warning", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("project", "track_pick_warning")
