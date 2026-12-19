"""`Runs`, `occupancy` and the Runs router reach a ported Step kind only through the registry
(ADR-0056): a static check that none compares a Step's kind to a literal where a kind answers.

A site is a comparison of a Step's type (`step.type`, `definition["type"]`, `Step.type`) with the
name of a kind, or a tuple of kind names. `ALLOWED` lists the sites of the kinds not yet ported;
each slice of T-764 that ports a kind removes its sites, and it is empty after the last.
"""

import ast
from pathlib import Path

import cdeck
from cdeck.workflows import step_kinds

PACKAGE = Path(cdeck.__file__).parent
FILES = ("workflows/runs.py", "workflows/occupancy.py", "routers/runs.py")
KIND_NAMES = set(step_kinds.kinds()) | step_kinds.UNPORTED

# (file, function, the kinds the site names): what is still compared by hand.
ALLOWED: set[tuple[str, str, tuple[str, ...]]] = {
    ("routers/runs.py", "_gate_count", ("gate",)),
    ("routers/runs.py", "read_run", ("combine",)),
    ("workflows/occupancy.py", "_walk", ("condition",)),
    ("workflows/occupancy.py", "changes_files", ("agent",)),
    ("workflows/occupancy.py", "changes_files", ("blockers",)),
    ("workflows/occupancy.py", "changes_files", ("combine",)),
    ("workflows/runs.py", "", ("blockers", "combine", "delegate", "issue", "task")),
    ("workflows/runs.py", "_begin_next", ("condition",)),
    ("workflows/runs.py", "_begin_next", ("gate",)),
    ("workflows/runs.py", "_begin_next", ("join",)),
    ("workflows/runs.py", "_begin_next", ("notify",)),
    ("workflows/runs.py", "_look_at_once", ("delegate",)),
    ("workflows/runs.py", "_look_at_once", ("task",)),
    ("workflows/runs.py", "_notify_near_limit", ("agent",)),
    ("workflows/runs.py", "_request", ("model",)),
    ("workflows/runs.py", "_resume", ("blockers",)),
    ("workflows/runs.py", "_resume", ("condition",)),
    ("workflows/runs.py", "_resume", ("gate",)),
    ("workflows/runs.py", "_resume", ("join",)),
    ("workflows/runs.py", "_resume", ("notify",)),
    ("workflows/runs.py", "_verifies", ("agent",)),
    ("workflows/runs.py", "accept", ("agent",)),
    ("workflows/runs.py", "accept", ("blockers", "combine")),
    ("workflows/runs.py", "answer_effects", ("delegate",)),
    ("workflows/runs.py", "answer_questions", ("combine",)),
    ("workflows/runs.py", "asking_attempt", ("combine",)),
    ("workflows/runs.py", "reached_file_changing_step", ("agent",)),
    ("workflows/runs.py", "waiting_gate", ("gate",)),
}


def names_of(node: ast.AST) -> tuple[str, ...]:
    """The kind names among the string literals under the node."""
    return tuple(
        sorted(
            {
                n.value
                for n in ast.walk(node)
                if isinstance(n, ast.Constant)
                and isinstance(n.value, str)
                and n.value in KIND_NAMES
            }
        )
    )


def is_type_of_a_step(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute):
        return node.attr == "type"
    if isinstance(node, ast.Subscript):
        return isinstance(node.slice, ast.Constant) and node.slice.value == "type"
    return False


def sites(path: Path) -> set[tuple[str, str, tuple[str, ...]]]:
    """Each place in the file that compares a Step's type with kind names, or lists several."""
    found: set[tuple[str, str, tuple[str, ...]]] = set()
    relative = path.relative_to(PACKAGE).as_posix()
    tree = ast.parse(path.read_text(encoding="utf-8"))

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            function = node.name
        compared = isinstance(node, ast.Compare) and any(
            is_type_of_a_step(n) for n in ast.walk(node)
        )
        listed = (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "in_"
            and any(is_type_of_a_step(n) for n in ast.walk(node))
        )
        several = isinstance(node, ast.Tuple | ast.List | ast.Set) and (
            sum(isinstance(e, ast.Constant) and e.value in KIND_NAMES for e in node.elts) > 1
        )
        if (compared or listed or several) and (names := names_of(node)):
            found.add((relative, function, names))
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, "")
    return found


def test_no_site_compares_a_step_to_a_kind_that_is_ported() -> None:
    ported = set(step_kinds.kinds())

    found = {site for file in FILES for site in sites(PACKAGE / file)}

    assert {site for site in found if ported & set(site[2])} == set(), "a ported kind by hand"


def test_the_sites_that_remain_are_the_allowed_ones() -> None:
    found = {site for file in FILES for site in sites(PACKAGE / file)}

    assert found == ALLOWED


def test_the_check_finds_a_comparison_of_a_step_to_a_kind(tmp_path: Path) -> None:
    source = tmp_path / "x.py"
    source.write_text(
        "def f(step, definition):\n"
        "    a = step.type == 'merge'\n"
        "    b = definition['type'] in ('agent', 'model')\n"
        "    c = query.where(col(Step.type).in_(('issue', 'gate')))\n"
        "    return step.name == 'merge'\n"
    )
    global PACKAGE
    previous, PACKAGE = PACKAGE, tmp_path
    try:
        assert sites(source) == {
            ("x.py", "f", ("merge",)),
            ("x.py", "f", ("agent", "model")),
            ("x.py", "f", ("gate", "issue")),
        }
    finally:
        PACKAGE = previous
