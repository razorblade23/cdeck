"""Which Tasks an Agent made

`task.made_by_agent` (ADR-0082), set as the Task is made, so that its Card in Intake can say so. Of
the Tasks there are by now it isn't known, and none is marked.

Revision ID: 0094
Revises: 0093
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0094"
down_revision: str | Sequence[str] | None = "0093"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "task",
        sa.Column("made_by_agent", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("task", "made_by_agent")
