"""How the GitHub adapter writes Comments, against a stand-in for the `gh` CLI."""

import json
import sys
from pathlib import Path

import pytest

from cdeck.github import GhCli, GitHubError

pytestmark = pytest.mark.heavy

# Records each call's arguments and answers with what the test says, failing if it says so.
STAND_IN = f"""#!{sys.executable}
import json, sys
from pathlib import Path

here = Path(__file__).parent
with (here / "calls.jsonl").open("a") as file:
    file.write(json.dumps(sys.argv[1:]) + "\\n")
answer = json.loads((here / "answer.json").read_text())
print(answer.get("stdout", ""))
print(answer.get("stderr", ""), file=sys.stderr)
sys.exit(answer.get("code", 0))
"""


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    stand_in = tmp_path / "gh"
    stand_in.write_text(STAND_IN)
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))

    def answer(**what) -> None:
        (tmp_path / "answer.json").write_text(json.dumps(what))

    def calls() -> list[list[str]]:
        log = tmp_path / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()]

    answer()
    return answer, calls


def test_a_comment_is_posted_with_its_body_as_a_raw_string(gh) -> None:
    _, calls = gh

    GhCli().post_comment("octo/alpha", 7, "hello {{ x }}")

    [call] = calls()
    assert call[-3:] == ["-f", "body=hello {{ x }}", "repos/octo/alpha/issues/7/comments"]


def test_a_refusal_is_a_github_error_naming_why(gh) -> None:
    answer, _ = gh
    answer(code=1, stderr="gh: Resource not accessible (HTTP 403)")

    with pytest.raises(GitHubError, match="not accessible"):
        GhCli().post_comment("octo/alpha", 7, "hi")
