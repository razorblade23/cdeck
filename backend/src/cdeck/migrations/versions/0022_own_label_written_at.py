"""Keep when cdeck's write of a label succeeded.

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ownlabel", sa.Column("written_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("ownlabel", "written_at")
