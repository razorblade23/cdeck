"""Let an Attempt keep its latest Activity line and when it was made (ADR-0034). No Attempt has
one, and none is made for an Attempt that has ended.

Revision ID: 0043
Revises: 0042
"""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attempt", sa.Column("activity_line", sa.String(), nullable=True))
    op.add_column("attempt", sa.Column("activity_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("attempt") as batch:
        batch.drop_column("activity_at")
        batch.drop_column("activity_line")
