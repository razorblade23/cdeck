"""The generic code does not know the Claude Code adapter (ADR-0009): a static check of what
cdeck's own modules import.
"""

import ast
from pathlib import Path

import pytest

import cdeck

PACKAGE = Path(cdeck.__file__).parent
ADAPTER = "cdeck.agents.claude_code"
# The Agent registry, which builds the Agents for app startup, and the files forwarding from the
# old paths of the adapter's hook and status line programs.
ALLOWED = {"agents/registry.py", "session_hook.py", "session_status_line.py"}


def imported_names(source: str, package: list[str]) -> set[str]:
    """Every module, or name in a module, that the source of a module in this package imports,
    wherever in it, spelled out in full.
    """
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            # One dot is the module's own package, and each further one the package above.
            base = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return names


def adapter_importers(root: Path) -> set[str]:
    """The files of the `cdeck` package at `root`, outside the adapter, that import it."""
    adapter = root.joinpath(*ADAPTER.split(".")[1:])
    found = set()
    for path in root.rglob("*.py"):
        if path.is_relative_to(adapter):
            continue
        package = [root.name, *path.relative_to(root).parent.parts]
        names = imported_names(path.read_text(encoding="utf-8"), package)
        if any(name == ADAPTER or name.startswith(f"{ADAPTER}.") for name in names):
            found.add(path.relative_to(root).as_posix())
    return found


def test_only_the_agent_registry_and_the_forwarding_files_import_the_claude_code_adapter() -> None:
    assert adapter_importers(PACKAGE) - ALLOWED == set()


@pytest.mark.parametrize(
    ("file", "source"),
    [
        ("config.py", "import cdeck.agents.claude_code"),
        ("config.py", "import cdeck.agents.claude_code.launching as launching"),
        ("config.py", "from cdeck.agents import claude_code"),
        ("config.py", "from cdeck.agents.claude_code import launching"),
        ("config.py", "from cdeck.agents.claude_code.launching import ClaudeCodeLauncher"),
        ("config.py", "def late():\n    from cdeck.agents.claude_code import launching"),
        ("config.py", "from .agents import claude_code"),
        ("config.py", "from .agents.claude_code.launching import ClaudeCodeLauncher"),
        ("agents/launcher.py", "from . import claude_code"),
        ("agents/launcher.py", "from .claude_code import launching"),
        ("agents/__init__.py", "from .claude_code import launching"),
        ("board/tasks.py", "from ..agents import claude_code"),
        ("board/tasks.py", "from ..agents.claude_code.launching import ClaudeCodeLauncher"),
        ("board/main.py", "from cdeck.agents import claude_code"),  # not app startup
    ],
)
def test_the_check_catches_every_way_of_importing_the_adapter(
    tmp_path: Path, file: str, source: str
) -> None:
    root = tmp_path / "cdeck"
    path = root / file
    path.parent.mkdir(parents=True)
    path.write_text(source)

    assert adapter_importers(root) - ALLOWED == {file}


@pytest.mark.parametrize(
    ("file", "source"),
    [
        ("config.py", "from cdeck.agents import reporting"),
        ("config.py", "from cdeck.agents.claude_code_notes import x"),
        ("config.py", "from .claude_code import x"),  # `cdeck.claude_code`, another module
        ("board/tasks.py", "from . import claude_code"),
        ("config.py", '"""Names `cdeck.agents.claude_code` without importing it."""'),
        ("agents/claude_code/launching.py", "from cdeck.agents.claude_code import program"),
    ],
)
def test_the_check_passes_what_does_not_import_the_adapter(
    tmp_path: Path, file: str, source: str
) -> None:
    root = tmp_path / "cdeck"
    path = root / file
    path.parent.mkdir(parents=True)
    path.write_text(source)

    assert adapter_importers(root) == set()
