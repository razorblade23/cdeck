"""Let a Task have a Parent Task: a column on Task, empty for a Task with no parent (ADR-0036).

Revision ID: 0052
Revises: 0051
"""

import sqlalchemy as sa
from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain statements, as a rebuild of the table would drop its AUTOINCREMENT (0048). No foreign
    # key constraint is made: SQLite cannot add one to a column, and cdeck does not enforce them.
    op.add_column("task", sa.Column("parent_id", sa.Integer(), nullable=True))
    op.create_index("ix_task_parent_id", "task", ["parent_id"])


def downgrade() -> None:
    op.drop_index("ix_task_parent_id", table_name="task")
    op.drop_column("task", "parent_id")
