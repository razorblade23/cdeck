"""Let a Run keep the Agent its Dispatch model belongs to (ADR-0033). Every Run that has a model
was given it for Claude Code, the only Agent that offered models.

Revision ID: 0042
Revises: 0041
"""

import sqlalchemy as sa
from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("model_agent", sa.String(), nullable=True))
    op.execute("UPDATE run SET model_agent = 'claude-code' WHERE model IS NOT NULL")


def downgrade() -> None:
    # A model chosen for another Agent is dropped: it was never a Claude Code model.
    op.execute(
        "UPDATE run SET model = NULL WHERE model_agent IS NOT NULL AND model_agent != 'claude-code'"
    )
    op.drop_column("run", "model_agent")
