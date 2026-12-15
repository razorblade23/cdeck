"""Keep the body and Notes a Run was approved with, for `{{ task }}` on a Local Task.

Revision ID: 0057
Revises: 0056
"""

import sqlalchemy as sa
from alembic import op

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("task_body", sa.String(), nullable=True))
    op.add_column("run", sa.Column("task_notes", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("run", "task_notes")
    op.drop_column("run", "task_body")
