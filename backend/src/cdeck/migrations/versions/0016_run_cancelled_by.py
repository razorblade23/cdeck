"""Record who Cancelled a Run.

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("cancelled_by", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("run", "cancelled_by")
