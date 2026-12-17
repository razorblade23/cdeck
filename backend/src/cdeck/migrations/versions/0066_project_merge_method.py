"""Give a Project the method Merge merges by (ADR-0042).

Revision ID: 0066
Revises: 0065
"""

import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column("merge_method", sa.String(), nullable=False, server_default="merge"),
    )


def downgrade() -> None:
    op.drop_column("project", "merge_method")
