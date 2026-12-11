"""Give a Task's Track one source vocabulary with the Run's: triage, escalation or override.

Revision ID: 0034
Revises: 0033
"""

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE task SET track_source = 'triage' WHERE track_source = 'run'")
    op.execute("UPDATE task SET track_source = 'override' WHERE track_source = 'user'")


def downgrade() -> None:
    op.execute(
        "UPDATE task SET track_source = 'run' WHERE track_source IN ('triage', 'escalation')"
    )
    op.execute("UPDATE task SET track_source = 'user' WHERE track_source = 'override'")
