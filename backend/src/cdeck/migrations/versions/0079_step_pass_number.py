"""The Pass of a Repeat step that a Step ran in (ADR-0063): None for a Step outside a Repeat.

Revision ID: 0079
Revises: 0078
"""

import sqlalchemy as sa
from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("step", sa.Column("pass_number", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("step", "pass_number")
