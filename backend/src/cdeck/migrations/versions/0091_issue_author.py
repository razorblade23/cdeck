"""The author of a Linked Task's Issue

`task.issue_author` is the login of who filed the Issue (ADR-0082). Tasks that exist already are
given it by their next Sync.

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
    op.add_column("task", sa.Column("issue_author", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("task", "issue_author")
