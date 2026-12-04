"""Let a Run be Asking, and keep each round's questions and Answer with its Attempt.

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attempt", sa.Column("questions", sa.String(), nullable=True))
    op.add_column("attempt", sa.Column("answer", sa.String(), nullable=True))
    _one_unfinished_run_per_task("state IN ('queued', 'running', 'at_gate', 'asking')")


def downgrade() -> None:
    _one_unfinished_run_per_task("state IN ('queued', 'running', 'at_gate')")
    op.drop_column("attempt", "answer")
    op.drop_column("attempt", "questions")


def _one_unfinished_run_per_task(unfinished: str) -> None:
    op.drop_index("ix_run_one_unfinished_per_task", table_name="run")
    op.create_index(
        "ix_run_one_unfinished_per_task",
        "run",
        ["task_id"],
        unique=True,
        sqlite_where=sa.text(unfinished),
    )
