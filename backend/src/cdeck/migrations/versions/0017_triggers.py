"""Add what label Triggers keep: cdeck's own label writes, gains waiting to begin a Run, the notes
left by dropped gains, and what a Run records of the Trigger that began it.

Revision ID: 0017
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0015"  # 0016 is reserved for another ticket: renumber when they merge
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("trigger_label", sa.String(), nullable=True))
    op.add_column("run", sa.Column("trigger_detected_at", sa.DateTime(), nullable=True))
    op.create_table(
        "ownlabel",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("issue_number", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_ownlabel_project_id", "ownlabel", ["project_id"])
    op.create_table(
        "triggerfiring",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("issue_number", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("workflow_id", sa.String(), nullable=False),
        sa.Column("detected_at", sa.DateTime(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
    )
    op.create_index("ix_triggerfiring_project_id", "triggerfiring", ["project_id"])
    op.create_table(
        "triggernote",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("workflow_name", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("message", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_triggernote_task_id", "triggernote", ["task_id"])


def downgrade() -> None:
    op.drop_table("triggernote")
    op.drop_table("triggerfiring")
    op.drop_table("ownlabel")
    op.drop_column("run", "trigger_detected_at")
    op.drop_column("run", "trigger_label")
