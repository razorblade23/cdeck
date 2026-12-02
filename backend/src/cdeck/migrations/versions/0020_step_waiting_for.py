"""Say what an Agent step waits for, and when the Plan limit holding it resets.

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("step", sa.Column("waiting_for", sa.String(), nullable=True))
    op.add_column("step", sa.Column("waiting_reset", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("step", "waiting_reset")
    op.drop_column("step", "waiting_for")
