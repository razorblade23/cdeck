"""Triggers read cdeck's own Labels, not the labels on GitHub (ADR-0036).

The stored copy of an Issue's labels (`task.issue_labels`) and the record of labels cdeck wrote to
GitHub (`ownlabel`) go. A firing is now about a Label you added, on a Linked or a Local Task, so
its Issue number may be empty. Firings waiting from the old way, which came from labels seen on
GitHub, are dropped: the upgrade fires nothing.

The Task's column is dropped in place, as rebuilding `task` would lose its AUTOINCREMENT (0048).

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
    op.execute("DELETE FROM triggerfiring")
    with op.batch_alter_table("triggerfiring") as batch:
        batch.alter_column("issue_number", existing_type=sa.Integer(), nullable=True)
    op.drop_table("ownlabel")
    op.drop_column("task", "issue_labels")


def downgrade() -> None:
    op.add_column("task", sa.Column("issue_labels", sa.JSON(), nullable=True))
    op.create_table(
        "ownlabel",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("issue_number", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("written_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_ownlabel_project_id", "ownlabel", ["project_id"])
    op.execute("DELETE FROM triggerfiring WHERE issue_number IS NULL")
    with op.batch_alter_table("triggerfiring") as batch:
        batch.alter_column("issue_number", existing_type=sa.Integer(), nullable=False)
