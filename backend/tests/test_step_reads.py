"""The fields that name a Step are marked in the schema, and `reads` follows each of them."""

import pytest

from cdeck.workflows import step_reads

MARKED = [(kind, path) for kind, paths in step_reads.naming_fields().items() for path in paths]


def test_the_schema_marks_the_fields_that_name_a_step():
    when = ("when", "value")
    assert step_reads.naming_fields() == {
        "when": [("value",)],  # the block the five kinds that take `when` refer to
        "agent": [when],
        "model": [when],
        "condition": [("value",)],
        "task": [when, ("create", "from")],
        "notify": [when],
        "delegate": [("tasks",), ("approved_by",)],
        "join": [("delegate",)],
        "combine": [("join",)],
        "repeat": [("until", "value")],
        "gate": [when],
    }


@pytest.mark.parametrize(("kind", "path"), MARKED)
def test_every_marked_field_gives_an_edge(kind: str, path: tuple[str, ...]):
    named: dict = {"id": "reader", "type": kind}
    held = named
    for key in path[:-1]:
        held = held.setdefault(key, {})
    held[path[-1]] = "writer.field" if kind in ("condition", "task") else "writer"

    reading, used_by = step_reads.reads({"steps": [{"id": "writer", "type": "agent"}, named]})

    assert reading["reader"] == ["writer"]
    assert used_by["writer"] == ["reader"]
