"""Keep the other Tasks of the Project that were busy as a file-changing step began (ADR-0035),
so that the branch check after it can leave out their parallel work. No Attempt has them, and
the check of one made before knows none.

Revision ID: 0046
Revises: 0045
"""

import sqlalchemy as sa
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "attempt", sa.Column("busy_tasks_before", sa.JSON(none_as_null=True), nullable=True)
    )


def downgrade() -> None:
    with op.batch_alter_table("attempt") as batch:
        batch.drop_column("busy_tasks_before")
