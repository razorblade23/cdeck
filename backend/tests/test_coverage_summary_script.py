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


def run_frontend(capsys, data: Path, report: Path) -> tuple[int, str]:
    arguments = ["--name", "`.ts` modules", "--data", str(data), "--report", str(report)]
    code = coverage_summary.main([*arguments, "--group", "frontend"])
    return code, capsys.readouterr().out


@pytest.fixture
def c8_report(tmp_path: Path) -> Path:
    """What c8's `json-summary` reporter writes."""
    path = tmp_path / "coverage-summary.json"
    lines = {"total": 200, "covered": 25, "skipped": 0, "pct": 12.5}
    path.write_text(json.dumps({"total": {"lines": lines}}))
    return path


def frontend_group(data: Path, status: int = 0) -> None:
    """Node's data is a directory of files, where coverage.py's is one file."""
    (data / "frontend.coverage").mkdir()
    (data / "frontend.coverage" / "coverage-1.json").write_text("{}")
    (data / "frontend.status").write_text(f"{status}\n")


def test_c8_report_gives_the_line_coverage(tmp_path: Path, c8_report: Path, capsys):
    frontend_group(tmp_path)
    assert run_frontend(capsys, tmp_path, c8_report) == (
        0,
        "- **`.ts` modules**: 12.5% of lines covered (25 of 200)\n",
    )


def test_failed_frontend_tests_make_the_figure_partial(tmp_path: Path, c8_report: Path, capsys):
    frontend_group(tmp_path, status=1)
    code, line = run_frontend(capsys, tmp_path, c8_report)
    assert code == 1
    assert line.endswith("**Partial figure: the frontend tests did not pass.**\n")


def test_an_empty_data_directory_is_no_data(tmp_path: Path, capsys):
    (tmp_path / "frontend.coverage").mkdir()
    (tmp_path / "frontend.status").write_text("0\n")
    code, line = run_frontend(capsys, tmp_path, tmp_path / "none.json")
    assert code == 1
    assert line == "- **`.ts` modules**: no figure. **No data from the frontend tests.**\n"
