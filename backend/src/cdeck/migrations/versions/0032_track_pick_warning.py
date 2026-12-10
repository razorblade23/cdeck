"""Let a Project hold a warning for a pick emptied by a renamed or deleted Workflow file.

Revision ID: 0032
Revises: 0031
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("project", sa.Column("track_pick_warning", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("project", "track_pick_warning")
