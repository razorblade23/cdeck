"""Record which Run and step wrote a Note or a Label, for a Task step's writes (ADR-0036).

Revision ID: 0058
Revises: 0057
"""

import sqlalchemy as sa
from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("note", sa.Column("run_id", sa.Integer(), nullable=True))
    op.add_column("note", sa.Column("step_key", sa.String(), nullable=True))
    op.add_column("tasklabel", sa.Column("run_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("tasklabel", "run_id")
    op.drop_column("note", "step_key")
    op.drop_column("note", "run_id")
