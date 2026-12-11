"""Let an Attempt keep the Backend and model it ran on, and a stopping Agent the Backend.

Revision ID: 0036
Revises: 0035
"""

import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attempt", sa.Column("backend", sa.String(), nullable=True))
    op.add_column("attempt", sa.Column("model", sa.String(), nullable=True))
    op.add_column("stoppingagent", sa.Column("backend", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("stoppingagent", "backend")
    op.drop_column("attempt", "model")
    op.drop_column("attempt", "backend")
