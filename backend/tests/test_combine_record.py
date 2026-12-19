"""The typed records of a Combine step: what is stored keeps its shape, and older records load."""

from typing import Any

from cdeck.workflows.branch_merging.record import (
    CombineMerge,
    Combining,
    combining_of,
    fix_merging,
    merge_of,
    set_combining,
    set_merge,
)
from cdeck.workflows.models import Attempt, Step

ENTRY = {"index": 0, "task_id": 3, "run_id": 4, "issue_number": None, "title": "A"}


def _combining() -> dict[str, Any]:
    return {
        "branch": "cdeck/1-parent",
        "worktree": "/w/1",
        "start": "a" * 40,
        "floor": "f" * 40,
        "left_at": "b" * 40,
        "asked": True,
        "unmerging": False,
        "waits": False,
        "open": True,
        "doing": "c" * 40,
        "rebuild": "d" * 40,
        "merges": [{"commit": "c" * 40, "child_branch": "cdeck/2-child", "entry": ENTRY}],
        "combined": [{**ENTRY, "commit": "c" * 40}],
        "left_out": [],
        "resolved": [{"merge_commit": "e" * 40, "shown": {"files": []}}],
        "seen": ["e" * 40],
    }


def _merging() -> dict[str, Any]:
    return {
        "branch": "cdeck/1-parent",
        "child_branch": "cdeck/2-child",
        "entry": ENTRY,
        "conflict": {
            "commit": "c" * 40,
            "into": "b" * 40,
            "paths": ["x.py"],
            "tree": "t" * 40,
            "markers": {"x.py": {"=======": 1}},
        },
        "onto": [ENTRY],
        "merged": [],
    }


def test_a_combining_record_round_trips() -> None:
    stored = _combining()
    record = Combining.from_stored(stored)
    assert record is not None
    assert record.to_stored() == stored
    assert record.put_back_target == "f" * 40


def test_a_combining_record_of_before_floor_asked_unmerging_doing_and_rebuild_loads() -> None:
    stored = _combining()
    for key in ("floor", "asked", "unmerging", "doing", "rebuild"):
        del stored[key]
    record = Combining.from_stored(stored)
    assert record is not None
    assert (record.floor, record.asked, record.unmerging) == (None, False, False)
    assert (record.doing, record.rebuild) == (None, None)
    assert record.put_back_target == "a" * 40


def test_no_combining_record_is_none() -> None:
    assert Combining.from_stored(None) is None
    step = Step(run_id=1, key="c", position=0, type="combine")
    assert combining_of(step) is None


def test_the_accessors_write_the_stored_shape() -> None:
    step = Step(run_id=1, key="c", position=0, type="combine")
    record = Combining.from_stored(_combining())
    set_combining(step, record)
    assert step.combining == _combining()
    set_combining(step, None)
    assert step.combining is None


def test_a_merging_record_round_trips() -> None:
    stored = _merging()
    record = CombineMerge.from_stored(stored)
    assert record is not None
    assert record.conflict.paths == ["x.py"]
    assert record.to_stored() == stored


def test_a_merging_record_with_a_resolution_round_trips() -> None:
    stored = {**_merging(), "resolution": {"merge_commit": "e" * 40, "files": ["x.py"]}}
    record = CombineMerge.from_stored(stored)
    assert record is not None and record.resolution is not None
    assert record.to_stored() == stored


def test_a_merging_record_that_kept_a_resolution_round_trips() -> None:
    stored = {
        **_merging(),
        "kept": {
            "at": _combining(),
            "resolution": {"merge_commit": "e" * 40, "files": ["x.py"]},
            "note": "Refs changed.",
        },
    }
    record = CombineMerge.from_stored(stored)
    assert record is not None and record.kept is not None
    assert record.kept.questions is None
    assert record.kept.at.branch == "cdeck/1-parent"
    assert record.to_stored() == stored


def test_a_merging_record_that_kept_questions_round_trips() -> None:
    stored = {
        **_merging(),
        "kept": {"at": _combining(), "questions": "Which one?", "note": "Refs changed."},
    }
    record = CombineMerge.from_stored(stored)
    assert record is not None and record.kept is not None
    assert record.kept.resolution is None and record.kept.questions == "Which one?"
    assert record.to_stored() == stored


def test_a_merging_record_of_before_the_children_were_noted_loads() -> None:
    stored = _merging()
    del stored["onto"], stored["merged"]
    record = CombineMerge.from_stored(stored)
    assert record is not None
    assert (record.onto, record.merged) == ([], [])
    assert (record.resolution, record.kept) == (None, None)


def test_there_is_no_merge_for_no_record_or_for_one_of_a_merge_step() -> None:
    attempt = Attempt(step_id=1, number=1, agent="a", directory="/d")
    assert merge_of(attempt) is None
    attempt.merging = fix_merging(2, [{"name": "lint"}])
    assert attempt.merging == {"fix": {"round": 2, "checks": [{"name": "lint"}]}}
    assert merge_of(attempt) is None


def test_set_merge_writes_the_stored_shape() -> None:
    attempt = Attempt(step_id=1, number=1, agent="a", directory="/d")
    set_merge(attempt, CombineMerge.from_stored(_merging()))
    assert attempt.merging == _merging()
    set_merge(attempt, None)
    assert attempt.merging is None
