"""Keep whether a cancelled step that is still stopping changed files, which tells the limit it
counts under (ADR-0035). The rows there are from before it was kept and count as file-changing.

Revision ID: 0047
Revises: 0046
"""

import sqlalchemy as sa
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "stoppingagent",
        sa.Column("changes_files", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    with op.batch_alter_table("stoppingagent") as batch:
        batch.drop_column("changes_files")
