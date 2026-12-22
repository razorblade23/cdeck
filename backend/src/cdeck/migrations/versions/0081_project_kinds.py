"""Kinds belong to each Project (ADR-0064): a `kinds` column on `project`, and the one
list for all Projects goes from the settings.

Every Project, archived ones too, gets a copy of the whole list as it was stored, so no Task's
Assessment or Track changes. Without the setting the column stays empty, which reads as the two
built-in Kinds.

Going back is lossy: the setting is the Kinds of all Projects together, by name, the description
of the first Project that has one of that name.

Revision ID: 0081
Revises: 0080
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None

BUILT_IN = ("technical", "human")


def upgrade() -> None:
    op.add_column("project", sa.Column("kinds", sa.JSON(), nullable=False, server_default="[]"))
    conn = op.get_bind()
    value = conn.execute(sa.text("select value from appsetting where key = 'kinds'")).scalar()
    if value:
        conn.execute(sa.text("update project set kinds = :v"), {"v": value})
    conn.execute(sa.text("delete from appsetting where key = 'kinds'"))


def downgrade() -> None:
    conn = op.get_bind()
    found: dict[str, str | None] = {}  # the description of each Kind, by name
    for (stored,) in conn.execute(sa.text("select kinds from project order by id")):
        items = json.loads(stored)
        written = {item["name"]: item.get("description") for item in items}
        for name in BUILT_IN:
            found.setdefault(name, written.get(name))
        for name, description in written.items():
            found.setdefault(name, description)
    if any(name not in BUILT_IN or description for name, description in found.items()):
        value = [{"name": name, "description": d} for name, d in found.items()]
        conn.execute(
            sa.text("insert into appsetting (key, value) values ('kinds', :v)"),
            {"v": json.dumps(value)},
        )
    op.drop_column("project", "kinds")
