"""The Priority you set on one Task

The column of ADR-0087. Empty leaves the Priority to the Task's Track or its Parent Run.

Revision ID: 0096
Revises: 0095
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0096"
down_revision: str | Sequence[str] | None = "0095"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain, never batch: a rebuild of `task` would drop its AUTOINCREMENT.
    op.add_column("task", sa.Column("priority", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "priority")
