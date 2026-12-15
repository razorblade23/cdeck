"""Record whether an Issue's labels were copied onto its Task as Labels (ADR-0036).

Existing Linked Tasks start as not copied, so their first Sync after the upgrade copies once.

Revision ID: 0051
Revises: 0050
"""

import sqlalchemy as sa
from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Added in place, as rebuilding the table would lose its AUTOINCREMENT (0048).
    op.add_column(
        "task",
        sa.Column("labels_copied", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("task", "labels_copied")
