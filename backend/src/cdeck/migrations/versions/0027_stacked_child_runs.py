"""Let a Child Run name the Child Run it builds on, and record where its branch began and ended.

Revision ID: 0027
Revises: 0026
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("blocked_by_run_id", sa.Integer(), nullable=True))
    op.add_column("run", sa.Column("base", sa.String(), nullable=True))
    op.add_column("run", sa.Column("end_commit", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("run", "end_commit")
    op.drop_column("run", "base")
    op.drop_column("run", "blocked_by_run_id")
