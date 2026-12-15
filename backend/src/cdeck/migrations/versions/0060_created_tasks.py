"""Keep which Child Tasks a Task step made, so a step carried out again finds them (ADR-0036).

Revision ID: 0060
Revises: 0059
"""

import sqlalchemy as sa
from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "createdtask",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("step_key", sa.String(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("task.id"), nullable=False),
    )
    op.create_index("ix_createdtask_run_id", "createdtask", ["run_id"])
    op.create_index("ix_createdtask_task_id", "createdtask", ["task_id"])
    op.create_index(
        "ix_createdtask_item", "createdtask", ["run_id", "step_key", "position"], unique=True
    )


def downgrade() -> None:
    op.drop_table("createdtask")
