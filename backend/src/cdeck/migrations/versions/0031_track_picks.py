"""Let a Project pick a Workflow per Track, and a Run record the Track it runs under.

Revision ID: 0031
Revises: 0030
"""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

PICKS = ("triage_workflow", "trivial_workflow", "small_workflow", "large_workflow")
RUN_TRACK = ("track", "track_source", "track_reason")


def upgrade() -> None:
    for name in PICKS:
        op.add_column("project", sa.Column(name, sa.String(), nullable=True))
    for name in RUN_TRACK:
        op.add_column("run", sa.Column(name, sa.String(), nullable=True))


def downgrade() -> None:
    for name in reversed(RUN_TRACK):
        op.drop_column("run", name)
    for name in reversed(PICKS):
        op.drop_column("project", name)
