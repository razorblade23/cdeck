"""Assessment changes a Run recorded (ADR-0061): an Escalate that left the Track as it was.

Revision ID: 0078
Revises: 0077
"""

import sqlalchemy as sa
from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("assessment_changes", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("run", "assessment_changes")
