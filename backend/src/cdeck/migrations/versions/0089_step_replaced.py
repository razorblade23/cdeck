"""Which Steps a Retry set aside to run them again

`step.replaced` is true for the records that a Retry of a Failed Merge step went back over, as the
branch had moved since the step named by `tested` ran (ADR-0073). The Steps run again as new
records; the earlier ones are kept, with their Attempts and Answers, and no longer count.

Revision ID: 0089
Revises: 0088
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0089"
down_revision: str | Sequence[str] | None = "0088"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "step", sa.Column("replaced", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("step", "replaced")
