"""Areas (ADR-0061): each Project's own ordered list, a name and a description for each.

Every Project starts with none.

Revision ID: 0076
Revises: 0075
"""

import sqlalchemy as sa
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("project", sa.Column("areas", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("project", "areas")
