"""The merging steps live behind one front (ADR-0055): a static check of what cdeck's own modules
import, in the style of `test_agent_imports.py` (ADR-0009).

No module outside `cdeck.workflows.branch_merging` imports anything under the package except the
package itself. Until the last slice of the move, ALLOWED names the private parts that are still
imported from outside. It may only shrink: a new import past the front fails, and so does an entry
that nothing imports any more.
"""

from pathlib import Path

import pytest
from test_agent_imports import PACKAGE, imported_names

FRONT = "cdeck.workflows.branch_merging"
INSIDE = PACKAGE / "workflows" / "branch_merging"

# The files of the package. Everything else the front names is the front's own.
PARTS = {
    "blockers",
    "branch",
    "conflicts",
    "gate",
    "record",
    "resolutions",
    "resolving",
    "steps",
}

# The private parts, by file, that code outside the package still imports (T-763, slices 2 to 4).
ALLOWED: dict[str, set[str]] = {
    "workflows/admission.py": {f"{FRONT}.blockers", f"{FRONT}.steps"},
    "workflows/merge_fixes.py": {f"{FRONT}.branch"},
    "workflows/retry_plan.py": {f"{FRONT}.blockers"},
    "workflows/run_lookup.py": {f"{FRONT}.blockers", f"{FRONT}.resolving"},
    "workflows/runs.py": {
        f"{FRONT}.blockers",
        f"{FRONT}.branch",
        f"{FRONT}.conflicts",
        f"{FRONT}.gate",
        f"{FRONT}.resolutions",
        f"{FRONT}.resolving",
        f"{FRONT}.steps",
    },
    "routers/runs.py": {f"{FRONT}.blockers", f"{FRONT}.gate", f"{FRONT}.resolutions"},
}


def private_imports(root: Path) -> dict[str, set[str]]:
    """What each file of the `cdeck` package at `root`, outside the merging package, imports from
    under the package, the front itself aside.
    """
    inside = root / "workflows" / "branch_merging"
    found: dict[str, set[str]] = {}
    for path in root.rglob("*.py"):
        if path.is_relative_to(inside):
            continue
        package = [root.name, *path.relative_to(root).parent.parts]
        names = imported_names(path.read_text(encoding="utf-8"), package)
        # `from cdeck.workflows.branch_merging.gate import settle` names the module and `settle`:
        # what counts is the part, which is the first name below the package.
        parts = {
            f"{FRONT}.{name.removeprefix(f'{FRONT}.').split('.')[0]}"
            for name in names
            if name.startswith(f"{FRONT}.")
            and name.removeprefix(f"{FRONT}.").split(".")[0] in PARTS
        }
        if parts:
            found[path.relative_to(root).as_posix()] = parts
    return found


def test_the_parts_are_the_files_of_the_package() -> None:
    assert {p.stem for p in INSIDE.glob("*.py")} - {"__init__"} == PARTS


def test_no_module_outside_the_package_imports_past_the_front_but_for_the_allow_list() -> None:
    found = private_imports(PACKAGE)

    assert {file: parts - ALLOWED.get(file, set()) for file, parts in found.items()} == {
        file: set() for file in found
    }


def test_the_allow_list_names_only_what_is_still_imported() -> None:
    found = private_imports(PACKAGE)

    assert {file: parts - found.get(file, set()) for file, parts in ALLOWED.items()} == {
        file: set() for file in ALLOWED
    }


@pytest.mark.parametrize(
    ("file", "source", "expected"),
    [
        ("workflows/runs.py", "from cdeck.workflows.branch_merging import gate", {"gate"}),
        ("workflows/runs.py", "from cdeck.workflows.branch_merging.gate import settle", {"gate"}),
        ("workflows/runs.py", "import cdeck.workflows.branch_merging.gate", {"gate"}),
        ("workflows/runs.py", "from .branch_merging import gate", {"gate"}),
        ("workflows/runs.py", "from .branch_merging.gate import settle", {"gate"}),
        ("routers/runs.py", "from ..workflows.branch_merging import steps", {"steps"}),
        (
            "routers/runs.py",
            "def f():\n    from cdeck.workflows.branch_merging import steps",
            {"steps"},
        ),
    ],
)
def test_the_check_catches_every_way_of_importing_a_part(
    tmp_path: Path, file: str, source: str, expected: set[str]
) -> None:
    root = tmp_path / "cdeck"
    (root / "workflows" / "branch_merging").mkdir(parents=True)
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)

    assert private_imports(root) == {file: {f"{FRONT}.{part}" for part in expected}}


@pytest.mark.parametrize(
    ("file", "source"),
    [
        ("workflows/runs.py", "from cdeck.workflows.branch_merging import combining_of"),
        ("workflows/runs.py", "from .branch_merging import CombineMerge"),
        ("workflows/runs.py", "from cdeck.workflows import combining"),
        ("workflows/branch_merging/steps.py", "from cdeck.workflows.branch_merging import gate"),
        ("workflows/branch_merging/gate.py", "from . import record"),
    ],
)
def test_the_check_passes_the_front_and_the_package_itself(
    tmp_path: Path, file: str, source: str
) -> None:
    root = tmp_path / "cdeck"
    path = root / file
    path.parent.mkdir(parents=True)
    path.write_text(source)

    assert private_imports(root) == {}
