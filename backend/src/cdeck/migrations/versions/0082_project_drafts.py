"""Project Drafts: Kinds, Areas and Tracks an Agent proposes, kept in the database (ADR-0065).

Revision ID: 0082
Revises: 0081
"""

import sqlalchemy as sa
from alembic import op

revision = "0082"
down_revision = "0081"


def upgrade() -> None:
    op.create_table(
        "projectdraft",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("kinds", sa.JSON(), nullable=False),
        sa.Column("areas", sa.JSON(), nullable=False),
        sa.Column("tracks", sa.JSON(), nullable=False),
        sa.Column("version", sa.String(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_projectdraft_project_id", "projectdraft", ["project_id"], unique=True)
    op.create_index("ix_projectdraft_task_id", "projectdraft", ["task_id"])


def downgrade() -> None:
    op.drop_table("projectdraft")
