"""The verifying that followed an Attempt (ADR-0052).

Revision ID: 0073
Revises: 0072
"""

import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0072"


def upgrade() -> None:
    op.add_column("attempt", sa.Column("verification", sa.JSON(none_as_null=True)))


def downgrade() -> None:
    op.drop_column("attempt", "verification")
