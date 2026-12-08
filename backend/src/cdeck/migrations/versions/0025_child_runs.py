"""Let a Run be a Child Run of another, with the Answer at a Gate that approved it.

Revision ID: 0025
Revises: 0024
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("parent_run_id", sa.Integer(), nullable=True))
    op.add_column("run", sa.Column("parent_step_key", sa.String(), nullable=True))
    op.add_column("run", sa.Column("approved_by_gate", sa.String(), nullable=True))
    op.add_column("run", sa.Column("approved_answer", sa.String(), nullable=True))
    op.add_column("run", sa.Column("approved_at", sa.DateTime(), nullable=True))
    op.create_index("ix_run_parent_run_id", "run", ["parent_run_id"])


def downgrade() -> None:
    op.drop_index("ix_run_parent_run_id", table_name="run")
    op.drop_column("run", "approved_at")
    op.drop_column("run", "approved_answer")
    op.drop_column("run", "approved_by_gate")
    op.drop_column("run", "parent_step_key")
    op.drop_column("run", "parent_run_id")
