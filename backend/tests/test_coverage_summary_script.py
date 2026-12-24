import importlib.util
import json
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "coverage_summary.py"
_spec = importlib.util.spec_from_file_location("coverage_summary_script", _PATH)
assert _spec and _spec.loader
coverage_summary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(coverage_summary)

TOTALS = {"percent_covered_display": "81.2", "covered_branches": 123, "num_branches": 200}


def group(data: Path, name: str, status: int = 0) -> None:
    (data / f"{name}.coverage").write_text("")
    (data / f"{name}.status").write_text(f"{status}\n")


@pytest.fixture
def report(tmp_path: Path) -> Path:
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({"totals": TOTALS}))
    return path


def run(capsys, data: Path, report: Path) -> tuple[int, str]:
    arguments = ["--name", "Backend", "--data", str(data), "--report", str(report)]
    code = coverage_summary.main([*arguments, "--group", "fast", "--group", "heavy"])
    return code, capsys.readouterr().out


def test_all_groups_passed(tmp_path: Path, report: Path, capsys):
    group(tmp_path, "fast")
    group(tmp_path, "heavy")
    assert run(capsys, tmp_path, report) == (
        0,
        "- **Backend**: 81.2% with branches measured (123 of 200 branches covered)\n",
    )


def test_missing_group_is_named(tmp_path: Path, report: Path, capsys):
    group(tmp_path, "fast")
    code, line = run(capsys, tmp_path, report)
    assert code == 1
    assert "81.2%" in line
    assert line.endswith("**Partial figure: no data from the heavy tests.**\n")


def test_data_without_a_status_is_missing(tmp_path: Path, report: Path, capsys):
    group(tmp_path, "fast")
    (tmp_path / "heavy.coverage").write_text("")
    code, line = run(capsys, tmp_path, report)
    assert code == 1
    assert "no data from the heavy tests" in line


def test_failed_tests_make_the_figure_partial(tmp_path: Path, report: Path, capsys):
    group(tmp_path, "fast", status=1)
    group(tmp_path, "heavy")
    code, line = run(capsys, tmp_path, report)
    assert code == 1
    assert line.endswith("**Partial figure: the fast tests did not pass.**\n")


def test_no_report(tmp_path: Path, capsys):
    code, line = run(capsys, tmp_path, tmp_path / "none.json")
    assert code == 1
    assert line == "- **Backend**: no figure. **No data from the fast and heavy tests.**\n"


def test_no_report_though_every_group_has_data(tmp_path: Path, capsys):
    group(tmp_path, "fast")
    group(tmp_path, "heavy")
    code, line = run(capsys, tmp_path, tmp_path / "none.json")
    assert code == 1
    assert line == "- **Backend**: no figure. **The report could not be made.**\n"
