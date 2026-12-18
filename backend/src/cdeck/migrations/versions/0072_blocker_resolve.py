"""The `resolve` a Delegate step gave a Child Run, kept on the Run as it was when the Run began
(ADR-0038).

Revision ID: 0072
Revises: 0071
"""

import sqlalchemy as sa
from alembic import op

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("blocker_resolve", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("run", "blocker_resolve")
