"""Keep every blocker of a Child Run, not only the first (ADR-0037).

Revision ID: 0061
Revises: 0060
"""

import sqlalchemy as sa
from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runblocker",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("blocked_by_run_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_runblocker_run_id", "runblocker", ["run_id"])
    op.create_index("ix_runblocker_blocked_by_run_id", "runblocker", ["blocked_by_run_id"])
    # The one blocker a Run had becomes its first.
    op.execute(
        "INSERT INTO runblocker (run_id, blocked_by_run_id, position) "
        "SELECT id, blocked_by_run_id, 0 FROM run WHERE blocked_by_run_id IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_table("runblocker")
