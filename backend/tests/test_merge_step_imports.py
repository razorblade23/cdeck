"""The Merge step lives behind one front (ADR-0055, "As built for the Merge step"): a static check
of what cdeck's own modules import, in the style of `test_branch_merging_imports.py`.

No module outside `cdeck.workflows.merge_step` imports anything under the package except the
package itself. The allowed reaches are two string targets, no imports: `conftest.py`'s monkeypatch
of `NO_CHECK_AFTER` and `test_merge_fixes_direct.py`'s of `read_excerpts`.
"""

import re
from pathlib import Path

import pytest
from test_agent_imports import PACKAGE, imported_names

FRONT = "cdeck.workflows.merge_step"
INSIDE = PACKAGE / "workflows" / "merge_step"

# The files of the package. Everything else the front names is the front's own.
PARTS = {"deciding", "finishing", "fixing", "kind", "resolving"}


def part_of(name: str) -> str | None:
    """The part of the package a dotted name reaches into, or None if it is not one."""
    if not name.startswith(f"{FRONT}."):
        return None
    part = name.removeprefix(f"{FRONT}.").split(".")[0]
    return part if part in PARTS else None


def string_targets(source: str) -> set[str]:
    """The parts a source file names as a string target, such as a monkeypatch of
    `cdeck.workflows.merge_step.deciding.NO_CHECK_AFTER`.
    """
    quoted = re.findall(r"""["']({re}(?:\.\w+)+)["']""".replace("{re}", re.escape(FRONT)), source)
    return {f"{FRONT}.{part}" for name in quoted if (part := part_of(name))}


def private_imports(root: Path) -> dict[str, set[str]]:
    """What each file of the `cdeck` package at `root`, outside the Merge step's package, imports
    from under the package, the front itself aside.
    """
    inside = root / "workflows" / "merge_step"
    found: dict[str, set[str]] = {}
    for path in root.rglob("*.py"):
        if path.is_relative_to(inside):
            continue
        package = [root.name, *path.relative_to(root).parent.parts]
        names = imported_names(path.read_text(encoding="utf-8"), package)
        parts = {f"{FRONT}.{part}" for name in names if (part := part_of(name))}
        if parts:
            found[path.relative_to(root).as_posix()] = parts
    return found


def test_the_parts_are_the_files_of_the_package() -> None:
    assert {p.stem for p in INSIDE.glob("*.py")} - {"__init__"} == PARTS


def test_the_old_flat_modules_are_gone() -> None:
    flat = PACKAGE / "workflows"
    assert not [
        p for p in ("merge_kind", "merge_steps", "merge_fixes") if (flat / f"{p}.py").exists()
    ]


def test_no_module_outside_the_package_imports_past_the_front() -> None:
    assert private_imports(PACKAGE) == {}


def test_tests_import_only_the_front() -> None:
    tests = Path(__file__).parent
    found = {
        path.name: names
        for path in tests.glob("*.py")
        if path.name != Path(__file__).name
        and (
            names := {
                f"{FRONT}.{part}"
                for n in imported_names(path.read_text(encoding="utf-8"), ["tests"])
                if (part := part_of(n))
            }
        )
    }
    assert found == {}


def test_tests_reach_past_the_front_by_string_target_only_where_allowed() -> None:
    tests = Path(__file__).parent
    found = {
        path.name: targets
        for path in tests.glob("*.py")
        if path.name != Path(__file__).name
        and (targets := string_targets(path.read_text(encoding="utf-8")))
    }
    assert found == {
        "conftest.py": {f"{FRONT}.deciding"},
        "test_merge_fixes_direct.py": {f"{FRONT}.fixing"},
    }


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('monkeypatch.setattr("cdeck.workflows.merge_step.deciding.X", 1)', {"deciding"}),
        ("patch('cdeck.workflows.merge_step.fixing.read_excerpts')", {"fixing"}),
        ('"cdeck.workflows.merge_step.MERGE"', set()),
        ('"cdeck.workflows.merge_step.other.X"', set()),
    ],
)
def test_the_check_finds_string_targets(source: str, expected: set[str]) -> None:
    assert string_targets(source) == {f"{FRONT}.{part}" for part in expected}


@pytest.mark.parametrize(
    ("file", "source", "expected"),
    [
        ("workflows/runs.py", "from cdeck.workflows.merge_step import kind", {"kind"}),
        (
            "workflows/runs.py",
            "from cdeck.workflows.merge_step.deciding import Skipped",
            {"deciding"},
        ),
        ("workflows/runs.py", "import cdeck.workflows.merge_step.fixing", {"fixing"}),
        ("workflows/runs.py", "from .merge_step import kind", {"kind"}),
        ("routers/runs.py", "from ..workflows.merge_step.kind import MERGE", {"kind"}),
    ],
)
def test_the_check_catches_every_way_of_importing_a_part(
    tmp_path: Path, file: str, source: str, expected: set[str]
) -> None:
    root = tmp_path / "cdeck"
    (root / "workflows" / "merge_step").mkdir(parents=True)
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)

    assert private_imports(root) == {file: {f"{FRONT}.{part}" for part in expected}}


@pytest.mark.parametrize(
    ("file", "source"),
    [
        ("workflows/runs.py", "from cdeck.workflows.merge_step import MERGE"),
        ("workflows/merge_step/kind.py", "from cdeck.workflows.merge_step import deciding"),
        ("workflows/merge_step/fixing.py", "from . import deciding"),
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
