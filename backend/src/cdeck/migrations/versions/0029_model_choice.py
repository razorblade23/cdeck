"""Let a Task and a Run keep the model chosen for them, and keep the Default model.

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("task", sa.Column("model", sa.String(), nullable=True))
    op.add_column("run", sa.Column("model", sa.String(), nullable=True))
    op.create_table(
        "appsetting",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("value", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("key"),
    )


def downgrade() -> None:
    op.drop_table("appsetting")
    op.drop_column("run", "model")
    op.drop_column("task", "model")
