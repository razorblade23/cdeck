"""Keep the Agents of cancelled steps that may still be running.

Revision ID: 0023
Revises: 0022
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stoppingagent",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("supervisor_pid", sa.Integer(), nullable=False),
        sa.Column("directory", sa.String(), nullable=False),
    )
    op.create_index("ix_stoppingagent_project_id", "stoppingagent", ["project_id"])
    op.create_index("ix_stoppingagent_task_id", "stoppingagent", ["task_id"])


def downgrade() -> None:
    op.drop_table("stoppingagent")
