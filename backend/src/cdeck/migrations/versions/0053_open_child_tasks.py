"""Store every open Child Task in Later: only Now and Done are places of its own (ADR-0036).

Revision ID: 0053
Revises: 0052
"""

from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A Child Task made before it had no place of its own may sit in Next. Plain statement, as a
    # rebuild of the table would drop its AUTOINCREMENT (0048).
    op.execute(
        "update task set \"column\" = 'later' where parent_id is not null and \"column\" = 'next'"
    )


def downgrade() -> None:
    pass  # which of them were in Next is not kept, and Later is a place they may be in
