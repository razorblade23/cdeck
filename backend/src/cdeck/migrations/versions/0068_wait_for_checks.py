"""Let a Merge step wait for checks: the Project's switch, and what a waiting step keeps
(ADR-0042).

The switch is on for every Project that exists. A Merge step could not wait before this, and a
Project that has none behaves as before.

Revision ID: 0068
Revises: 0067
"""

import sqlalchemy as sa
from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column("wait_for_checks", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("step", sa.Column("checks_wait_started_at", sa.DateTime(), nullable=True))
    op.add_column("step", sa.Column("checks_looked_at", sa.DateTime(), nullable=True))
    op.add_column(
        "step", sa.Column("checks_seen", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("step", "checks_seen")
    op.drop_column("step", "checks_looked_at")
    op.drop_column("step", "checks_wait_started_at")
    op.drop_column("project", "wait_for_checks")
