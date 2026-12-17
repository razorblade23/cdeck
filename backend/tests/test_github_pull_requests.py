"""How the GitHub adapter finds and opens a Pull request, against a stand-in for the `gh` CLI."""

import json
import sys
from pathlib import Path

import pytest

from cdeck.github import GhCli, GitHubError

pytestmark = pytest.mark.heavy

# Records each call's arguments and answers by its first two words, as the test says.
STAND_IN = f"""#!{sys.executable}
import json, sys
from pathlib import Path

here = Path(__file__).parent
with (here / "calls.jsonl").open("a") as file:
    file.write(json.dumps(sys.argv[1:]) + "\\n")
answers = json.loads((here / "answers.json").read_text())
answer = answers.get(" ".join(sys.argv[1:3]), {{}})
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

    def answer(**by_command: dict) -> None:
        (tmp_path / "answers.json").write_text(json.dumps(by_command))

    def calls() -> list[list[str]]:
        return [json.loads(x) for x in (tmp_path / "calls.jsonl").read_text().splitlines()]

    answer()
    return answer, calls


def test_the_open_pull_request_of_a_branch_is_asked_of_github(gh) -> None:
    answer, calls = gh
    answer(**{"pr list": {"stdout": json.dumps([{"url": "https://github.com/o/a/pull/3"}])}})

    assert GhCli().open_pull_request("o/a", "cdeck/1-x") == "https://github.com/o/a/pull/3"

    [call] = calls()
    assert call[:2] == ["pr", "list"]
    assert call[call.index("--repo") + 1] == "o/a"
    assert call[call.index("--head") + 1] == "cdeck/1-x"
    assert call[call.index("--state") + 1] == "open"


def test_a_branch_without_an_open_pull_request_has_none(gh) -> None:
    answer, _ = gh
    answer(**{"pr list": {"stdout": "[]"}})

    assert GhCli().open_pull_request("o/a", "cdeck/1-x") is None


def test_an_answer_that_is_not_understood_is_a_failure(gh) -> None:
    answer, _ = gh
    answer(**{"pr list": {"stdout": "nonsense"}})

    with pytest.raises(GitHubError):
        GhCli().open_pull_request("o/a", "cdeck/1-x")


def test_a_pull_request_is_opened_as_a_draft_against_the_default_branch(gh) -> None:
    answer, calls = gh
    answer(
        **{
            "repo view": {"stdout": "trunk"},
            "pr create": {"stdout": "Creating...\nhttps://github.com/o/a/pull/4"},
        }
    )

    url = GhCli().create_draft_pull_request("o/a", "cdeck/1-x", "A title", "Closes #1")

    assert url == "https://github.com/o/a/pull/4"
    create = calls()[-1]
    assert create[:2] == ["pr", "create"]
    assert "--draft" in create
    assert create[create.index("--base") + 1] == "trunk"
    assert create[create.index("--head") + 1] == "cdeck/1-x"
    assert create[create.index("--title") + 1] == "A title"
    assert create[create.index("--body") + 1] == "Closes #1"
    assert "--ready" not in create


def test_a_refusal_by_gh_is_a_failure_with_its_reason(gh) -> None:
    answer, _ = gh
    answer(
        **{
            "repo view": {"stdout": "trunk"},
            "pr create": {"code": 1, "stderr": "a pull request already exists"},
        }
    )

    with pytest.raises(GitHubError, match="already exists"):
        GhCli().create_draft_pull_request("o/a", "b", "t", "")
