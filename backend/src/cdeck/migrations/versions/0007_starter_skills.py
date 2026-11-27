"""Add StarterSkill: the skills switched on as Starter skills.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "starterskill",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("project.id"), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
    )
    op.create_index(
        "ix_starterskill_global_name",
        "starterskill",
        ["name"],
        unique=True,
        sqlite_where=sa.text("project_id IS NULL"),
    )
    op.create_index(
        "ix_starterskill_project_name", "starterskill", ["project_id", "name"], unique=True
    )


def downgrade() -> None:
    op.drop_table("starterskill")
