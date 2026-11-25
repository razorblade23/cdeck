"""Give Task its Issue fields; all stay empty for a Local Task.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("issue_number", sa.Integer(), nullable=True))
    op.add_column("task", sa.Column("issue_state", sa.String(), nullable=True))
    op.add_column("task", sa.Column("issue_labels", sa.JSON(), nullable=True))
    op.add_column("task", sa.Column("issue_url", sa.String(), nullable=True))
    op.create_index("ix_task_project_issue", "task", ["project_id", "issue_number"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_task_project_issue", table_name="task")
    op.drop_column("task", "issue_url")
    op.drop_column("task", "issue_labels")
    op.drop_column("task", "issue_state")
    op.drop_column("task", "issue_number")
