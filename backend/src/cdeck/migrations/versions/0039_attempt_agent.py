"""Let an Attempt record its Agent, hold a token limit and token count, and have no conversation
id until its Agent says one (ADR-0030). Every Attempt there is ran on Claude Code.

Revision ID: 0039
Revises: 0038
"""

import sqlalchemy as sa
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("attempt") as batch:
        batch.add_column(
            sa.Column("agent", sa.String(), nullable=False, server_default="claude-code")
        )
        batch.add_column(sa.Column("token_limit", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("tokens_used", sa.Integer(), nullable=True))
        batch.alter_column("conversation_id", existing_type=sa.String(), nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("attempt") as batch:
        batch.alter_column("conversation_id", existing_type=sa.String(), nullable=False)
        batch.drop_column("tokens_used")
        batch.drop_column("token_limit")
        batch.drop_column("agent")
