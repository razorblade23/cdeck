"""How a list is written in a Step's text: one item to a line (docs/workflows/spec.md)."""

from cdeck.workflows.rendering import as_text, render


def test_a_list_of_sub_issue_entries_reads_number_and_title_a_line_each() -> None:
    entries = [
        {"index": 0, "task_id": 4, "run_id": 9, "issue_number": 12, "title": "First"},
        {"index": 1, "task_id": 5, "run_id": 10, "issue_number": 13, "title": "Second"},
    ]

    assert as_text(entries) == "#12 First\n#13 Second"
    assert render("Left out:\n{{ combine.left_out }}", {"combine.left_out": entries}) == (
        "Left out:\n#12 First\n#13 Second"
    )


def test_a_list_of_plain_values_is_still_a_line_each() -> None:
    assert as_text(["a", 2, True]) == "a\n2\ntrue"
    assert as_text([]) == ""


def test_a_conflict_that_was_resolved_names_its_files_too() -> None:
    entry = {
        "task_id": 9,
        "task_number": 4,
        "issue_number": None,
        "title": "First",
        "files": ["a.txt", "b.txt"],
    }

    assert as_text([{**entry, "other_files": []}, {**entry, "other_files": ["c.txt"]}]) == (
        "T-4 First: a.txt, b.txt\nT-4 First: a.txt, b.txt; also changed c.txt"
    )
