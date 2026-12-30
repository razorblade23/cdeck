"""Whether a Run is ready to merge, and where the branch was around an Attempt

`run.merge_verdict` holds a Run's verdict (ADR-0073); null for a Run that is not judged. Of the
Steps that a Merge step's `reviewed` or `tested` names, `attempt.head_before` and `head_after` hold
the commit the Task's branch was at as the Attempt began and ended.

Revision ID: 0088
Revises: 0087
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0088"
down_revision: str | Sequence[str] | None = "0087"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("run", sa.Column("merge_verdict", sa.JSON(), nullable=True))
    op.add_column("attempt", sa.Column("head_before", sa.String(), nullable=True))
    op.add_column("attempt", sa.Column("head_after", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("attempt", "head_after")
    op.drop_column("attempt", "head_before")
    op.drop_column("run", "merge_verdict")
