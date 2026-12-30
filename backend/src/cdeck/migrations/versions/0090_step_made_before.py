"""The commits a Retried Merge step made itself before

`step.made_before` lists the commits a Merge step made itself, by `resolve` or `fix_checks`, before
it was Retried. The Retry clears the step's output, where they were listed, as its rounds begin
anew; without them the step would take its own commit for one that nothing tested (ADR-0073).

Revision ID: 0090
Revises: 0089
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0090"
down_revision: str | Sequence[str] | None = "0089"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("step", sa.Column("made_before", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("step", "made_before")
