"""Record the blocker whose dropping Cancelled a waiting Run (ADR-0039).

Revision ID: 0065
Revises: 0063
"""

import sqlalchemy as sa
from alembic import op

revision = "0065"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("dropped_blocker_id", sa.Integer(), nullable=True))
    op.add_column("run", sa.Column("dropped_blocker_title", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("run", "dropped_blocker_title")
    op.drop_column("run", "dropped_blocker_id")
