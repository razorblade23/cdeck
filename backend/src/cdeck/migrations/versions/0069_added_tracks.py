"""Tracks you add in Settings (ADR-0043): each Project's picks for them.

The Tracks themselves are an AppSetting, which needs no migration. Every Project starts with no
pick for an added Track; its four picks of before stay in their columns.

Revision ID: 0069
Revises: 0068
"""

import sqlalchemy as sa
from alembic import op

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column("added_track_workflows", sa.JSON(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("project", "added_track_workflows")
