"""The shared reporting module, and the programs that report through it from inside a Session."""

import ast
import os
import shlex
import sys
from pathlib import Path

from tmux_server import Tmux, new, project_dir

import cdeck

PACKAGE = Path(os.path.abspath(cdeck.__file__)).parent


def test_the_reporting_module_imports_only_the_standard_library() -> None:
    source = (PACKAGE / "agents" / "reporting.py").read_text()

    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import"
            assert node.module is not None
            imported.add(node.module.split(".")[0])

    assert imported <= sys.stdlib_module_names


def test_a_new_session_runs_the_programs_of_the_claude_code_adapter(
    tmux: Tmux, tmp_path: Path
) -> None:
    tmux.host().launch(1, str(project_dir(tmp_path)), new())
    settings = tmux.settings()
    [group] = settings["hooks"]["Stop"]
    [hook] = group["hooks"]
    adapter = PACKAGE / "agents" / "claude_code"

    # Each run by its path, apart from installed packages.
    run = [sys.executable, "-I", "-S"]
    assert shlex.split(hook["command"])[:4] == [*run, str(adapter / "session_hook.py")]
    status_line = shlex.split(settings["statusLine"]["command"])
    assert status_line[:5] == ["exec", *run, str(adapter / "session_status_line.py")]
