"""A Note's Category and Superseded mark

The columns of ADR-0084. Of the Notes there are by now, only those whose opening text and author
tell what they are get a Category: Continuation and Carry-over Notes. In each Task every
Continuation Note but the newest is Superseded by the newest. The openings are written out here, as
a migration goes by what cdeck wrote then.

Revision ID: 0095
Revises: 0094
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0095"
down_revision: str | Sequence[str] | None = "0094"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_HEADING = "# Continuation Note"
_CARRY_OVER = (
    "Answered before this Task moved from ",
    "Answered while this Task was triaged as ",
)

_note = sa.table(
    "note",
    sa.column("id", sa.Integer),
    sa.column("task_id", sa.Integer),
    sa.column("author", sa.String),
    sa.column("text", sa.String),
    sa.column("created_at", sa.DateTime),
    sa.column("category", sa.String),
    sa.column("superseded_by_note_id", sa.Integer),
    sa.column("superseded_marked_by", sa.String),
    sa.column("superseded_at", sa.DateTime),
)


def _is_continuation(text: str) -> bool:
    heading, _, rest = text.strip().partition("\n")
    return heading.rstrip() == _HEADING and bool(rest.strip())


def upgrade() -> None:
    op.add_column("note", sa.Column("category", sa.String(), nullable=True))
    op.add_column("note", sa.Column("superseded_by_note_id", sa.Integer(), nullable=True))
    op.add_column("note", sa.Column("superseded_by_task_id", sa.Integer(), nullable=True))
    op.add_column("note", sa.Column("superseded_marked_by", sa.String(), nullable=True))
    op.add_column("note", sa.Column("superseded_at", sa.DateTime(), nullable=True))
    op.create_index("ix_note_superseded_by_note_id", "note", ["superseded_by_note_id"])
    op.create_index("ix_note_superseded_by_task_id", "note", ["superseded_by_task_id"])

    connection = op.get_bind()
    query = sa.select(_note.c.id, _note.c.task_id, _note.c.author, _note.c.text)
    query = query.where(_note.c.author.in_(("agent", "cdeck")))
    continuations: dict[int, list[int]] = {}  # by Task, oldest first
    carry_overs: list[int] = []
    for note in connection.execute(query.order_by(_note.c.created_at, _note.c.id)):
        if note.author == "agent" and _is_continuation(note.text):
            continuations.setdefault(note.task_id, []).append(note.id)
        elif note.author == "cdeck" and note.text.startswith(_CARRY_OVER):
            carry_overs.append(note.id)

    def update(ids: list[int], **values: object) -> None:
        for note_id in ids:
            connection.execute(_note.update().where(_note.c.id == note_id).values(**values))

    update(carry_overs, category="carry-over")
    now = datetime.now(UTC).replace(tzinfo=None)
    for ids in continuations.values():
        *earlier, newest = ids
        update(ids, category="continuation")
        update(
            earlier,
            superseded_by_note_id=newest,
            superseded_marked_by="cdeck",
            superseded_at=now,
        )


def downgrade() -> None:
    op.drop_index("ix_note_superseded_by_task_id", "note")
    op.drop_index("ix_note_superseded_by_note_id", "note")
    for column in (
        "superseded_at",
        "superseded_marked_by",
        "superseded_by_task_id",
        "superseded_by_note_id",
        "category",
    ):
        op.drop_column("note", column)
