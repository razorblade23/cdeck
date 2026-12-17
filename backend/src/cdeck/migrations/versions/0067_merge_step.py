"""Let a Run Merge by itself: the Project's switch, and what a Merge step keeps on its Step
(ADR-0042).

The switch is off for every Project that exists, so that nothing changes until it is turned on.

Revision ID: 0067
Revises: 0066
"""

import sqlalchemy as sa
from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project",
        sa.Column("merge_without_you", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("step", sa.Column("end_commit", sa.String(), nullable=True))
    op.add_column("step", sa.Column("skip_reason", sa.String(), nullable=True))
    op.add_column(
        "step", sa.Column("finish_owed", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("step", "finish_owed")
    op.drop_column("step", "skip_reason")
    op.drop_column("step", "end_commit")
    op.drop_column("project", "merge_without_you")
