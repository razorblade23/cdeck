"""Let a Child Run note that its Issue was edited after cdeck wrote it.

Revision ID: 0028
Revises: 0027
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("issue_edit_note", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("run", "issue_edit_note")
