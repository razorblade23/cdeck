"""Let a Step record its own definition, which a Gate that cdeck writes itself needs.

Revision ID: 0030
Revises: 0029
"""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("step", sa.Column("definition", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("step", "definition")
