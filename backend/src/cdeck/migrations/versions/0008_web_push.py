"""Add VapidKeyPair and PushSubscription, for Notifications by web push.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vapidkeypair",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("private_key", sa.String(), nullable=False),
        sa.Column("public_key", sa.String(), nullable=False),
    )
    op.create_table(
        "pushsubscription",
        sa.Column("endpoint", sa.String(), primary_key=True),
        sa.Column("p256dh", sa.String(), nullable=False),
        sa.Column("auth", sa.String(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("pushsubscription")
    op.drop_table("vapidkeypair")
