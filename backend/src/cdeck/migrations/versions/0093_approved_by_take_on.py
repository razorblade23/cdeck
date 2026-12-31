"""Which Runs a Take on approved

`run.approved_by_take_on` (ADR-0082): such a Run, on setting a Task's first Assessment, begins the
Track's Workflow only where the Track starts when taken on. No Run there is by now was approved so.

Revision ID: 0093
Revises: 0092
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0093"
down_revision: str | Sequence[str] | None = "0092"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "run",
        sa.Column("approved_by_take_on", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("run", "approved_by_take_on")
