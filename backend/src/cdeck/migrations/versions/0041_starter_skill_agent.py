"""Let a StarterSkill belong to an Agent (ADR-0030). Every Starter skill there is is Claude
Code's, and the same name can now be one for each Agent.

Revision ID: 0041
Revises: 0040
"""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_starterskill_global_name", table_name="starterskill")
    op.drop_index("ix_starterskill_project_name", table_name="starterskill")
    with op.batch_alter_table("starterskill") as batch:
        batch.add_column(
            sa.Column("agent", sa.String(), nullable=False, server_default="claude-code")
        )
    op.create_index(
        "ix_starterskill_global_name",
        "starterskill",
        ["agent", "name"],
        unique=True,
        sqlite_where=sa.text("project_id IS NULL"),
    )
    op.create_index(
        "ix_starterskill_project_name",
        "starterskill",
        ["project_id", "agent", "name"],
        unique=True,
    )


def downgrade() -> None:
    # What other Agents had is lost: the names were unique only within an Agent.
    op.execute("DELETE FROM starterskill WHERE agent != 'claude-code'")
    op.drop_index("ix_starterskill_global_name", table_name="starterskill")
    op.drop_index("ix_starterskill_project_name", table_name="starterskill")
    with op.batch_alter_table("starterskill") as batch:
        batch.drop_column("agent")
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
