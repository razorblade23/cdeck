"""Which Attempts are Verify rounds (ADR-0053).

Revision ID: 0074
Revises: 0073
"""

import sqlalchemy as sa
from alembic import op

revision = "0074"
down_revision = "0073"


def upgrade() -> None:
    op.add_column("attempt", sa.Column("verify_round", sa.JSON(none_as_null=True)))


def downgrade() -> None:
    op.drop_column("attempt", "verify_round")
