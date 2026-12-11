"""Let a Task record the Agent of its last conversation (ADR-0030). Every conversation there is
ran on Claude Code.

Revision ID: 0040
Revises: 0039
"""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("task") as batch:
        batch.add_column(
            sa.Column("agent", sa.String(), nullable=False, server_default="claude-code")
        )


def downgrade() -> None:
    with op.batch_alter_table("task") as batch:
        batch.drop_column("agent")
