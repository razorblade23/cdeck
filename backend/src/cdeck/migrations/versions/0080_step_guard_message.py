"""The message of the Guard that stopped the Run at a Step (ADR-0063): None for any other Step.

Revision ID: 0080
Revises: 0079
"""

import sqlalchemy as sa
from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("step", sa.Column("guard_message", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("step", "guard_message")
