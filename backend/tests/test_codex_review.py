"""The block that makes Codex the main reviewer of `small`, `trivial` and `breakdown` (T-1174): it
is pasted into the shipped files here as its own instructions say, and a Run of `small` is carried
through with it, with Codex working and with its Plan limit reached.

The Project is laid out unlike this repository: a Makefile, no GitHub and no tests of its own.
"""

# ruff: noqa: F811  (`gearbox` is a fixture)

import json
import re
from pathlib import Path

import pytest
import stand_in_claude
import stand_in_codex
import yaml
from fastapi.testclient import TestClient
from reference_helpers import DESCRIBED, SKILLS, SUITE, WORKFLOWS, fixed, reviewed
from test_findings import finding
from test_review_loop import (
    BAR,
    PASS_1,
    built,
    gearbox,  # noqa: F401  (a fixture)
    installed_in,
    ready,
    shape,
    spaced,
    start,
    steps_of,
)
from test_tasks import make_task
from workflow_helpers import listed, write_workflow

from cdeck.workflows import starting_points

NAMES = ["small", "trivial", "breakdown"]
BLOCK = starting_points.TEMPLATES.parent / "codex-review.md"
# The tested text of the marking step (T-1155, first Note).
MARKING = """\
# In Pass 1
Another reviewer has reviewed the work on this branch. Decide what becomes of each of its
findings, at the end. Its grades are that reviewer's proposal, not a ruling: you decide each
one. Open the code behind every finding yourself, and grade it by what you find there. If one
number holds several separate problems, make each a finding of its own. An item that only
reports what was checked needs no entry. You need not review the work again. If you come upon a
problem that is not on the list, add it.
"""


def fences() -> tuple[str, str, str, str]:
    """The snippets of the block, in order: `find`, the keys of `review`, its Pass 1 and the end of
    its prompt."""
    found = re.findall(r"^```\w+\n(.*?)^```$", BLOCK.read_text(), re.M | re.S)
    assert len(found) == 4
    return tuple(found)  # type: ignore[return-value]


def cut(text: str, start: str, end: str) -> tuple[str, str, str]:
    """`text` in three: before `start`, from it up to `end`, and from `end` on."""
    a = text.index(start)
    b = text.index(end, a)
    return text[:a], text[a:b], text[b:]


def pasted(name: str) -> str:
    """The shipped file with the block pasted in, as the block says."""
    find, keys, pass_1, ending = fences()
    text = (WORKFLOWS / f"{name}.yaml").read_text()
    if name == "breakdown":
        before, _, after = cut(text, "      - id: plain\n", "        prompt: |\n")
        _, header, _ = cut(find, "      - id: find\n", "        prompt: |\n")
        text = before + header + after
    else:
        if name == "trivial":
            find = find.replace("          ## Agent brief\n          {{ brief.brief }}\n", "")
        at = text.rindex("      # ", 0, text.index("      - id: review\n"))
        text = text[:at] + find + "\n" + text[at:]

    before, review, after = cut(text, "      - id: review\n", "      - id: page-check\n")
    review = re.sub(r"^        skill: .*\n", "", review, flags=re.M)
    head, _, rest = cut(review, "        model: ", "        findings: ")
    review = head + keys + rest
    head, _, rest = cut(review, "          # In Pass 1\n", "          # From Pass 2 on\n")
    review = head + pass_1 + rest
    if name == "breakdown":
        head, _, rest = cut(review, "          ## Another review\n", "          ## Your findings")
        review = head + rest
        head, _, rest = cut(review, " The skill code-review is", "\n          The branch holds")
        review = head + rest
    head, rest = review.split("        output:\n")
    review = head + ending + "        output:\n" + rest
    return before + review + after


@pytest.mark.parametrize("name", NAMES)
def test_each_file_with_the_block_pasted_in_is_valid(
    client: TestClient, workflows: Path, gearbox: dict, name: str
) -> None:
    task = make_task(client, gearbox["id"])
    text = pasted(name)
    write_workflow(workflows, name, text.replace("projects: [cdeck]", "projects: [gearbox]"))
    implement = (WORKFLOWS / "implement.yaml").read_text()
    write_workflow(
        workflows, "implement", implement.replace("projects: [cdeck]", "projects: [gearbox]")
    )

    entry = next(e for e in listed(client, task["id"]) if e["id"] == name)

    assert entry["unusable_reason"] is None, entry["unusable_reason"]


@pytest.mark.parametrize("name", NAMES)
def test_what_the_pasted_steps_are(tmp_path: Path, name: str) -> None:
    path = tmp_path / f"{name}.yaml"
    path.write_text(pasted(name))
    steps = steps_of(path)

    assert [s["id"] for s in steps["polish"]["steps"]] == ["find", "review", "page-check", "fix"]
    find, review = steps["find"], steps["review"]
    assert "run no review skill" in find["prompt"]
    assert "run no review skill" in review["prompt"].lower()
    assert {k: v for k, v in find.items() if k not in ("prompt", "output")} == {
        "id": "find",
        "type": "agent",
        "notes": ["spec", "brief", "decision", "research", "triage", "plain"],
        "when": {"value": "polish.pass", "in": [1]},
        "changes_files": False,
        "agent": "codex",
        "model": "gpt-6.3-astra",
        "thinking": "high",
        "keep_model": True,
        "grants": ["python"],
        "limits": {"minutes": 45, "tokens": 12_000_000},
        "fallback": {"agent": "claude-code", "model": "sonnet", "thinking": "high"},
    }
    assert list(find["output"]["properties"]) == ["report"]
    assert spaced(PASS_1.replace("# In Pass 1", "# What to look at")) in spaced(find["prompt"])
    assert spaced(
        BAR.replace("when the Task", "when the spec").replace("the Task\ndoesn't", "")
    ).split("secret")[0] in spaced(find["prompt"]).replace(
        "when the spec doesn't", "when the spec doesn't"
    )
    assert "skill" not in review
    assert (review["model"], review["thinking"], review["keep_model"]) == ("opus", "medium", True)
    assert review["limits"] == {"minutes": 30, "usd": 5}
    prompt = spaced(review["prompt"])
    assert spaced(MARKING) in prompt
    assert "code-review" not in prompt
    assert "Look at all of these" not in prompt
    assert prompt.endswith("Only Pass 1 goes through them. {{ find.report }}")
    assert "plain." not in review["prompt"]
    assert "gpt" not in prompt and "Codex" not in prompt
    shipped = steps_of(WORKFLOWS / f"{name}.yaml")
    # The bar and the rest are as they were.
    later = "# From Pass 2 on"
    kept = shipped["review"]["prompt"].split(later)[1].split("## Another review")[0]
    kept = kept.split("## Your findings")[0]
    assert kept in review["prompt"]
    for key in ("output", "ask", "guard", "findings"):
        assert review[key] == shipped["review"][key]
    for step in ("page-check", "fix"):
        assert steps[step] == shipped[step]
    if name == "breakdown":
        assert find["prompt"] == shipped["plain"]["prompt"]


@pytest.mark.parametrize("name", NAMES)
def test_the_shipped_files_stay_on_claude_and_point_to_the_block(name: str) -> None:
    for folder in (WORKFLOWS, starting_points.TEMPLATES):
        text = (folder / f"{name}.yaml").read_text()

        assert text.count("codex-review.md") == 1
        head = text.split("version:")[0]
        assert "`cdeck workflow guide` prints the block" in " ".join(head.split()).replace("# ", "")
        for step in steps_of(folder / f"{name}.yaml").values():
            assert step.get("agent") is None and "fallback" not in step, step["id"]
        assert yaml.safe_load(text).get("agent") is None


def test_the_docs_show_the_block_the_package_holds() -> None:
    assert (WORKFLOWS / "codex-review.md").read_text() == BLOCK.read_text()


@pytest.fixture
def codex_beside(claude: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = stand_in_codex.install(tmp_path / "codex-bin")
    monkeypatch.setenv("PATH", stand_in_codex.in_path(directory))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return directory


REPORT = "1. blocking, lib/total.kt:7 adds twice."
CODEX_WORKS = {
    "lines": [
        stand_in_codex.thread_started(),
        stand_in_codex.agent_message(json.dumps({"report": REPORT})),
        stand_in_codex.turn_completed(),
    ],
}
CODEX_REACHED = {
    "lines": [
        stand_in_codex.thread_started(),
        {"type": "turn.failed", "error": {"message": "You've hit your usage limit."}},
    ],
    "exit_code": 1,
}


@pytest.mark.heavy
@pytest.mark.parametrize("limit_reached", [False, True], ids=["codex", "plan-limit"])
def test_a_run_of_small_with_codex_in_the_loop(
    client: TestClient,
    claude: Path,
    codex_beside: Path,
    workflows: Path,
    gearbox: dict,
    limit_reached: bool,
) -> None:
    installed_in(workflows, "small", pasted("small"))
    stand_in_codex.script(codex_beside, **(CODEX_REACHED if limit_reached else CODEX_WORKS))
    fallback = [{"report": REPORT}] if limit_reached else []
    second = reviewed("clean", finding(state="fixed"))

    _, run = start(
        client,
        claude,
        gearbox,
        "small",
        built(),
        *fallback,
        reviewed("fix"),
        fixed(),
        second,
        SUITE,
        DESCRIBED,
    )

    assert ready(run), run["merge_verdict"]
    assert shape(run, "find", "review", "fix") == [
        ("find", 1, "succeeded"),
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("find", 2, "skipped"),
        ("review", 2, "succeeded"),
        ("fix", 2, "skipped"),
    ]
    [find, *_] = [s for s in run["steps"] if s["key"] == "find"]
    agents = [a["agent"] for a in find["attempts"]]
    assert agents == (["codex", "claude-code"] if limit_reached else ["codex"])
    assert len(stand_in_codex.calls(codex_beside)) == 1
    prompts = [c["stdin"] for c in stand_in_claude.calls(claude)]
    marking = [p for p in prompts if "Another reviewer has reviewed" in p]
    assert [REPORT in p for p in marking] == [True, True]  # the prompt holds it in Pass 2 too
    assert all("{{" not in p for p in prompts)
    # Only `review` owns a list.
    assert {one["step_key"] for one in run["findings"]} == {"review"}
    assert SKILLS
