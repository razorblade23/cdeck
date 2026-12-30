"""The shipped `small`, `trivial` and `implement` Workflows: the Agent that writes the code checks
its own diff and looks at the pages it changed before it returns, knowing what you said (T-1170).
The Project here is a bare one, laid out unlike this repository.
"""

# ruff: noqa: E501  (the tested prompt text stands here line by line)

from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_git import FakeGit
from fastapi.testclient import TestClient
from reference_helpers import SKILLS, WORKFLOWS, at_a_gate, brief, implemented
from run_helpers import dispatched, finished
from test_gate_steps import answer
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.workflows import starting_points

# The steps that write the code, by Workflow.
AUTHORS = {"small": "implement", "trivial": "implement", "implement": "build"}

# The tested wording of the experiments (T-1155, first Note): a change to it needs a new one.
SELF_CHECK = """\
Before you return, read your own diff against the merge-base and go through this list:
1. Every point of the Task and its brief, one by one: the code that does it, and the test that would fail if that code were
   wrong. Do what is missing. A test that a wrong version would still pass is missing too.
2. Every function you find changed: an input, a state, an order of events or a failure halfway that gives a wrong outcome for a
   user, an operator or data. Follow it through the code that calls it, not only the diff.
3. Text the change made false: search the repository for the names, numbers and behaviour that changed, in documents, comments
   and messages.
4. The repository's written standards and glossary, for the changed lines: `CLAUDE.md` and `AGENTS.md`, at the root and in each
   directory you changed, and the documents they point to.
5. Anything a user would notice that the Task does not ask for, or that it names as out of scope: remove it.
Fix what is really wrong. A defect needs a trigger you can name, a path through code you have read, and a wrong outcome. "Could"
or "might" is not enough, and a missing mechanism (a retry, a lock, a limit) is not a defect by itself. Keep each fix as small as
it can be. Commit what you fixed, and list in `checked` what you found and fixed.
"""

PAGES = """\
If you changed what a user sees or can do on a page, look at it yourself at phone and desktop size, the way the repository
documents. Leave the app built, and put in `pages` the commands that show each page and state. Otherwise leave `pages` empty.
"""

GOAL = (
    "Start with `Goal`, one or two sentences on what is different for whom afterwards, in place"
    " of a summary, and end with `Out of scope`. If you can't tell what the Task is for, ask;"
    " don't make up a Goal."
)


def steps_of(path: Path) -> dict[str, dict]:
    return {s["id"]: s for s in yaml.safe_load(path.read_text())["steps"]}


def spaced(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.parametrize("folder", [WORKFLOWS, starting_points.TEMPLATES], ids=["docs", "shipped"])
@pytest.mark.parametrize("name", AUTHORS)
def test_the_author_is_sonnet_at_high_and_checks_its_own_work(folder: Path, name: str) -> None:
    step = steps_of(folder / f"{name}.yaml")[AUTHORS[name]]
    prompt = step["prompt"]

    assert (step["model"], step["thinking"]) == ("sonnet", "high")
    assert "keep_model" not in step
    assert spaced(f"{SELF_CHECK}\n{PAGES}") in spaced(prompt)
    assert "{{ your_words }}" in prompt
    assert {"checked", "pages"} <= set(step["output"]["required"])
    assert {"checked", "pages"} <= set(step["output"]["properties"])


def test_the_child_runs_author_puts_the_commands_in_its_summary_and_has_no_review() -> None:
    steps = steps_of(WORKFLOWS / "implement.yaml")

    assert "Put the commands of `pages` in `summary` too" in spaced(steps["build"]["prompt"])
    assert [s["type"] for s in steps.values()] == ["agent", "notify"]


def test_the_brief_of_small_says_what_the_change_is_for_and_what_is_out_of_scope() -> None:
    assert GOAL in spaced(steps_of(WORKFLOWS / "small.yaml")["brief"]["prompt"])


@pytest.mark.parametrize("name", AUTHORS)
def test_a_run_tells_the_author_to_check_its_work_and_what_you_said(
    client: TestClient, git: FakeGit, claude: Path, workflows: Path, tmp_path: Path, name: str
) -> None:
    repository = tmp_path / "gearbox"
    git.make_repository(repository)
    (repository / "Makefile").write_text("check:\n\tgo test ./...\n")
    project = updated(
        client, make_project(client, repository, "gearbox")["id"], parallel_sessions=True
    )
    text = (WORKFLOWS / f"{name}.yaml").read_text()
    write_workflow(workflows, name, text.replace("projects: [cdeck]", "projects: [gearbox]"))
    task = make_task(client, project["id"], "Shift sooner")
    git.commits_on_add = True
    built = implemented(checked="Nothing wrong.", pages="")
    results = [brief(), built] if name == "small" else [built]
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in results
        ],
    )

    run = dispatched(client, task["id"], name)
    if name == "small":
        at_a_gate(client, run["id"])
        assert answer(client, run["id"], "go", "Keep the old gear names.").status_code == 200
    finished(client, run["id"])

    call = stand_in_claude.calls(claude)[len(results) - 1]
    assert call["argv"][call["argv"].index("--effort") + 1] == "high"
    assert call["argv"][call["argv"].index("--model") + 1] == "sonnet"
    assert spaced(SELF_CHECK) in spaced(call["stdin"])
    said = call["stdin"].split("## What the user said during this Run\n")[1]
    assert ("Keep the old gear names." if name == "small" else "(nothing)") in said
    assert "{{" not in call["stdin"]
