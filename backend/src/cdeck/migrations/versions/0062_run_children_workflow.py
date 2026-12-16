"""Remember the Workflow last chosen for Run children in each Project (ADR-0037).

Revision ID: 0062
Revises: 0061
"""

import sqlalchemy as sa
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("project", sa.Column("run_children_workflow", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("project", "run_children_workflow")
