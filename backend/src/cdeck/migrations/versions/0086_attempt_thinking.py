"""Let an Attempt keep the Thinking level it was told to use (ADR-0033).

Revision ID: 0086
Revises: 0085
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0086"
down_revision: str | None = "0085"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("attempt", sa.Column("thinking", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("attempt", "thinking")
