"""Let a fallback Attempt keep the note on why the local one failed, and the Step hold it until
that Attempt starts.

Revision ID: 0037
Revises: 0036
"""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attempt", sa.Column("note", sa.String(), nullable=True))
    op.add_column("step", sa.Column("fallback_note", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("step", "fallback_note")
    op.drop_column("attempt", "note")
