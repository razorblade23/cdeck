"""Keep the ignore rules in force as a file-changing step began, so that the checks after it can
leave out ignored paths (ADR-0013). No Attempt has them, and the checks of one made before are
as they were.

Revision ID: 0044
Revises: 0043
"""

import sqlalchemy as sa
from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "attempt", sa.Column("ignore_rules_before", sa.JSON(none_as_null=True), nullable=True)
    )


def downgrade() -> None:
    with op.batch_alter_table("attempt") as batch:
        batch.drop_column("ignore_rules_before")
