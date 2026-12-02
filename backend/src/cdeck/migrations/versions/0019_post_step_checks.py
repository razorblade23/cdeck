"""Keep what the checks after a file-changing step compare, and what Accept shows.

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attempt", sa.Column("refs_before", sa.JSON(none_as_null=True), nullable=True))
    op.add_column(
        "attempt", sa.Column("configuration_before", sa.JSON(none_as_null=True), nullable=True)
    )
    op.add_column("step", sa.Column("ref_changes", sa.JSON(none_as_null=True), nullable=True))
    op.add_column(
        "step", sa.Column("accepted", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("step", "accepted")
    op.drop_column("step", "ref_changes")
    op.drop_column("attempt", "configuration_before")
    op.drop_column("attempt", "refs_before")
