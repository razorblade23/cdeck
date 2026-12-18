"""An Agent resolves a Combine step's Conflicts (ADR-0038): where the step has got to with its
merges, on the Step, and the merge an Attempt is for, on the Attempt.

Revision ID: 0070
Revises: 0069
"""

import sqlalchemy as sa
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("step", sa.Column("combining", sa.JSON(), nullable=True))
    op.add_column("attempt", sa.Column("merging", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("attempt", "merging")
    op.drop_column("step", "combining")
