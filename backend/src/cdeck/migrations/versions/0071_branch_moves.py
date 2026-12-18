"""The moves of a branch that cdeck made itself in a Combine step (ADR-0038), on the Step, so that
the branch check after another Task's step leaves them out.

Revision ID: 0071
Revises: 0070
"""

import sqlalchemy as sa
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("step", sa.Column("branch_moves", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("step", "branch_moves")
