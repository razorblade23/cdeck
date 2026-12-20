"""Workflow Drafts: text an Agent proposes for a Workflow file, kept in the database (ADR-0060).

Revision ID: 0075
Revises: 0074
"""

import sqlalchemy as sa
from alembic import op

revision = "0075"
down_revision = "0074"


def upgrade() -> None:
    op.create_table(
        "workflowdraft",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("file_id", sa.String(), nullable=False),
        sa.Column("is_new", sa.Boolean(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.Column("version", sa.String(), nullable=True),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_workflowdraft_file_id", "workflowdraft", ["file_id"], unique=True)
    op.create_index("ix_workflowdraft_task_id", "workflowdraft", ["task_id"])


def downgrade() -> None:
    op.drop_table("workflowdraft")
