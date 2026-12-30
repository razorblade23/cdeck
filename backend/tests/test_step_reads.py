"""The fields that name a Step are marked in the schema, and `reads` follows each of them."""

import pytest

from cdeck.workflows import step_reads

MARKED = [(kind, path) for kind, paths in step_reads.naming_fields().items() for path in paths]


def test_the_schema_marks_the_fields_that_name_a_step():
    when = ("when", "value")
    assert step_reads.naming_fields() == {
        "when": [("value",)],  # the block the five kinds that take `when` refer to
        "agent": [when, ("settles", "findings")],
        "model": [when],
        "condition": [("value",)],
        "task": [when, ("create", "from")],
        "notify": [when],
        "delegate": [("tasks",), ("approved_by",)],
        "join": [("delegate",)],
        "combine": [("join",)],
        "repeat": [("until", "value"), ("until", "*", "value")],  # one, or each of a list
        "untilItem": [("value",)],  # an item of that list
        "gate": [when],
        "merge": [  # one, or each of a list, each as a bare name or as `{value, in}`
            ("reviewed",),
            ("reviewed", "value"),
            ("reviewed", "*"),
            ("reviewed", "*", "value"),
            ("tested",),
            ("tested", "value"),
        ],
    }


@pytest.mark.parametrize(("kind", "path"), MARKED)
def test_every_marked_field_gives_an_edge(kind: str, path: tuple[str, ...]):
    value: object = "writer.field" if kind in ("condition", "task") else "writer"
    for key in reversed(path):
        value = [value] if key == "*" else {key: value}
    assert isinstance(value, dict)
    named = {"id": "reader", "type": kind, **value}

    reading, used_by = step_reads.reads({"steps": [{"id": "writer", "type": "agent"}, named]})

    assert reading["reader"] == ["writer"]
    assert used_by["writer"] == ["reader"]
