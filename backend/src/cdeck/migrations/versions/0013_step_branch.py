"""Record which branch a Condition step took.

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("step", sa.Column("branch", sa.String(), nullable=True))
    op.add_column(
        "step",
        sa.Column("took_otherwise", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("step", "took_otherwise")
    op.drop_column("step", "branch")
