"""Setting a Workflow file's `name:` in its text, all else as written."""

import pytest

from cdeck.workflows import files
from cdeck.workflows.name_splice import renamed


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("name: old\nversion: 1\n", "name: new\nversion: 1\n", id="plain"),
        pytest.param(
            "# top\nname: old  # why\nversion: 1\n",
            "# top\nname: new  # why\nversion: 1\n",
            id="comments",
        ),
        pytest.param("name: 'old'\n", "name: 'new'\n", id="single quoted"),
        pytest.param('name: "old"\n', 'name: "new"\n', id="double quoted"),
        pytest.param("name: old\r\nx: 1\r\n", "name: new\r\nx: 1\r\n", id="crlf"),
        pytest.param("name: old", "name: new", id="no last newline"),
        pytest.param("name: x\nname: old\n", "name: x\nname: new\n", id="the last of two"),
    ],
)
def test_the_name_is_replaced_in_place(text: str, expected: str) -> None:
    assert renamed(text, None, "new") == expected


@pytest.mark.parametrize("new", ["123", "1.0", "true", "null", "yes", "2020-01-01", "0x1f", ".inf"])
def test_a_name_that_would_read_as_something_else_is_quoted(new: str) -> None:
    changed = renamed("name: old\nversion: 1\n", None, new)

    assert files.load(changed)[0] == {"name": new, "version": 1}
    assert changed.endswith("\nversion: 1\n")


def test_only_the_old_name_is_replaced_when_one_is_given() -> None:
    assert renamed("name: a\n", "a", "b") == "name: b\n"
    assert renamed("name: Something else\n", "a", "b") == "name: Something else\n"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("version: 1\n", id="no name"),
        pytest.param("name:\nversion: 1\n", id="empty name"),
        pytest.param("x: &n old\nname: *n\n", id="alias"),
        pytest.param("name: &n old\nx: *n\n", id="anchored"),
        pytest.param("name: !!str old\n", id="tagged"),
        pytest.param("name: [old]\n", id="not a scalar"),
        pytest.param("name: |\n  old\n", id="block scalar"),
        pytest.param("x: &t {name: old}\n<<: *t\n", id="merged"),
        pytest.param("name: old\nsteps: [\n", id="not yaml"),
        pytest.param("- name: old\n", id="not a mapping"),
        pytest.param("name: new\n", id="already the new name"),
    ],
)
def test_a_name_that_cannot_be_changed_in_place_is_kept(text: str) -> None:
    assert renamed(text, None, "new") == text
