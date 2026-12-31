"""When a Task was taken on

`task.taken_on_at` (ADR-0082). Every Task there is by now was taken on: it is marked as of the time
it was made, and none moves.

Revision ID: 0091
Revises: 0090
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0091"
down_revision: str | Sequence[str] | None = "0090"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("task", sa.Column("taken_on_at", sa.DateTime(), nullable=True))
    op.execute("UPDATE task SET taken_on_at = created_at")


def downgrade() -> None:
    op.drop_column("task", "taken_on_at")
