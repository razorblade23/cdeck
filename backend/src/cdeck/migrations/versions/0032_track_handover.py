"""Let a Run record the Track change it ended with and the Run it handed over to.

Revision ID: 0032
Revises: 0031
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

TEXT = ("track_to", "track_to_reason", "track_note")
RUN_IDS = ("follow_on_run_id", "carried_from_run_id")


def upgrade() -> None:
    for name in TEXT:
        op.add_column("run", sa.Column(name, sa.String(), nullable=True))
    for name in RUN_IDS:
        op.add_column("run", sa.Column(name, sa.Integer(), nullable=True))


def downgrade() -> None:
    for name in reversed(RUN_IDS + TEXT):
        op.drop_column("run", name)
