"""Give Task its Handoff note; existing Tasks have none.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("handoff_text", sa.String(), nullable=True))
    op.add_column(
        "task",
        sa.Column("handoff_is_excerpt", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "task",
        sa.Column("handoff_by_user", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("task", sa.Column("handoff_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    for column in ("handoff_at", "handoff_by_user", "handoff_is_excerpt", "handoff_text"):
        op.drop_column("task", column)
