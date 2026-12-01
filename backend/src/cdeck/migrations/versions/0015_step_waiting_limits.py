"""Hold the limits of the Attempt an Agent step waits to start.

Revision ID: 0015
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("step", sa.Column("waiting_limits", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("step", "waiting_limits")
