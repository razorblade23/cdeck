"""How the GitHub adapter writes labels and Comments, against a stand-in for the `gh` CLI."""

import json
import sys
from pathlib import Path

import pytest

from cdeck.github import GhCli, GitHubError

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


def test_labels_are_added_in_one_call_as_a_list(gh) -> None:
    _, calls = gh

    GhCli().add_labels("octo/alpha", 7, ["bug", "needs info"])

    [call] = calls()
    assert call[-5:] == [
        "-f",
        "labels[]=bug",
        "-f",
        "labels[]=needs info",
        "repos/octo/alpha/issues/7/labels",
    ]
    assert call[call.index("-X") + 1] == "POST"


def test_each_label_is_removed_by_its_own_encoded_name_and_one_the_issue_lacks_is_no_failure(
    gh,
) -> None:
    answer, calls = gh
    answer(code=1, stderr="gh: Label does not exist (HTTP 404)")

    GhCli().remove_labels("octo/alpha", 7, ["a/b", "c d"])

    assert [call[-1] for call in calls()] == [
        "repos/octo/alpha/issues/7/labels/a%2Fb",
        "repos/octo/alpha/issues/7/labels/c%20d",
    ]


def test_a_comment_is_posted_with_its_body_as_a_raw_string(gh) -> None:
    _, calls = gh

    GhCli().post_comment("octo/alpha", 7, "hello {{ x }}")

    [call] = calls()
    assert call[-3:] == ["-f", "body=hello {{ x }}", "repos/octo/alpha/issues/7/comments"]


def test_the_repos_labels_are_the_names_on_every_page(gh) -> None:
    answer, calls = gh
    # what `--jq "[.[].name] | tojson"` prints: one JSON array per page, per line
    pages = [["bug", "needs info", "café ✨"], ['["not", "a list"]', "null"], []]
    answer(stdout="\n".join(json.dumps(page) for page in pages))

    assert GhCli().repo_labels("octo/alpha") == {
        "bug",
        "needs info",
        "café ✨",
        '["not", "a list"]',
        "null",
    }
    [call] = calls()
    assert "--paginate" in call
    assert "--slurp" not in call


def test_labels_that_are_not_understood_are_a_github_error(gh) -> None:
    answer, _ = gh
    for stdout in ("not json", '{"name": "bug"}', "[1, 2]"):
        answer(stdout=stdout)
        with pytest.raises(GitHubError, match="understand"):
            GhCli().repo_labels("octo/alpha")


def test_a_refusal_is_a_github_error_naming_why(gh) -> None:
    answer, _ = gh
    answer(code=1, stderr="gh: Resource not accessible (HTTP 403)")

    with pytest.raises(GitHubError, match="not accessible"):
        GhCli().post_comment("octo/alpha", 7, "hi")
    with pytest.raises(GitHubError, match="not accessible"):
        GhCli().remove_labels("octo/alpha", 7, ["bug"])
