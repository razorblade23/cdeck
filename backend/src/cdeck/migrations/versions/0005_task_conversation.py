"""Give Task the id of its last conversation; existing Tasks have none.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("conversation_id", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "conversation_id")
