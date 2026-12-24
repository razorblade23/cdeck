"""Labels and Run cancelling can each be imported first: no cycle, and so no lazy import to hide
one. Each is checked in a fresh Python process, where nothing is imported yet.
"""

import subprocess
import sys

import pytest

LABELS = "cdeck.board.labels"
TABLE = "cdeck.board.label_table"
BLOCKERS = "cdeck.board.blockers"
CANCELLING = "cdeck.workflows.cancelling"


def loaded_by(module: str) -> set[str]:
    """The cdeck modules that importing the module first loads."""
    program = f"import sys, {module}; print(*[m for m in sys.modules if m.startswith('cdeck')])"
    done = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return set(done.stdout.split())


@pytest.mark.heavy
def test_labels_can_be_imported_first_and_brings_cancelling_with_it() -> None:
    assert CANCELLING in loaded_by(LABELS)


@pytest.mark.heavy
def test_cancelling_can_be_imported_first_and_does_not_reach_labels() -> None:
    assert LABELS not in loaded_by(CANCELLING)


@pytest.mark.heavy
def test_the_label_table_imports_neither_cancelling_nor_blockers() -> None:
    assert not {CANCELLING, BLOCKERS, LABELS} & loaded_by(TABLE)
