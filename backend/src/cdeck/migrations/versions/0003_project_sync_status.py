"""Give Project its Sync status; both stay empty until its first Sync.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("project", sa.Column("last_synced_at", sa.DateTime(), nullable=True))
    op.add_column("project", sa.Column("last_sync_error", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("project", "last_sync_error")
    op.drop_column("project", "last_synced_at")
