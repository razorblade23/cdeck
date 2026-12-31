"""The loop that ends in the shipped `small` and `trivial` (T-1171): one review sets a list of
findings, a Page check uses the changed pages, only blocking findings send the work back and at most
twice, what still blocks waits at a Gate, and the Run says whether it is ready to merge.

The Project is laid out unlike this repository: a Makefile, no GitHub and no tests of its own
beside what the stand-in Agent reports.
"""

# ruff: noqa: E501  (the tested prompt text stands here line by line)

from pathlib import Path

import pytest
import stand_in_claude
import yaml
from fake_git import FakeGit
from fastapi.testclient import TestClient
from reference_helpers import (
    DESCRIBED,
    SKILLS,
    SUITE,
    WORKFLOWS,
    at_a_gate,
    brief,
    commits_in,
    fixed,
    implemented,
    page_checked,
    reviewed,
    tidied,
    took,
)
from run_helpers import dispatched, finished
from test_findings import finding
from test_gate_steps import answer
from test_notes import notes_of
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.workflows import files, starting_points

BOTH = ["small", "trivial"]
FOLDERS = pytest.mark.parametrize(
    "folder", [WORKFLOWS, starting_points.TEMPLATES], ids=["docs", "shipped"]
)
TIDY_UP = {"grade": "tidy_up", "basis": "none", "title": "The README is stale"}
STOPPED_AT_THE_REVIEW = "You stopped it at the review. Nothing was merged."
STOPPED_AT_THE_PAGES = "You stopped it at the Page check. Nothing was merged."


def built(pages: str = "") -> dict:
    return implemented(pages=pages)


# --- The files --------------------------------------------------------------------------------


def steps_of(path: Path) -> dict[str, dict]:
    """Every step of the file by its id, those inside the Repeat too."""
    found: dict[str, dict] = {}
    for step in yaml.safe_load(path.read_text())["steps"]:
        found[step["id"]] = step
        found.update({s["id"]: s for s in step.get("steps", [])})
        for branch in (step.get("cases") or {}).values():
            found.update({s["id"]: s for s in branch})
    return found


def spaced(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.parametrize("name", BOTH)
def test_the_copy_shipped_is_the_reference_file(name: str) -> None:
    reference = (WORKFLOWS / f"{name}.yaml").read_text()

    assert (starting_points.TEMPLATES / f"{name}.yaml").read_text() == reference
    assert yaml.safe_load(reference)["version"] == 2


@FOLDERS
@pytest.mark.parametrize("name", BOTH)
def test_the_steps_their_models_limits_and_keys(folder: Path, name: str) -> None:
    path = folder / f"{name}.yaml"
    top = [s["id"] for s in yaml.safe_load(path.read_text())["steps"]]
    steps = steps_of(path)
    before = ["brief", "approve", "category-ready", "relabel-ready", "post-brief"]

    assert top == (before if name == "small" else []) + [
        "implement",
        "polish",
        "stuck-note",
        "overrule",
        "look",
        "tidy",
        "suite",
        "describe",
        "merge",
        "report-merged",
    ]
    polish = steps["polish"]
    assert [s["id"] for s in polish["steps"]] == ["review", "page-check", "fix"]
    assert (polish["max"], polish["last_pass"]) == (3, "check_only")
    assert polish["until"] == [
        {"value": "review.verdict", "in": ["clean"]},
        {"value": "page-check.verdict", "in": ["clean"]},
    ]
    assert "guard" not in polish
    ran_as = {
        key: (
            steps[key].get("model"),
            steps[key].get("thinking"),
            steps[key].get("keep_model", False),
            steps[key].get("limits", {}).get("minutes"),
        )
        for key in ("implement", "review", "page-check", "fix", "tidy", "suite", "describe")
    }
    assert ran_as == {
        "implement": ("sonnet", "high", False, 60),
        "review": ("sonnet", "high", True, 30),
        "page-check": ("sonnet", "high", True, 60),
        "fix": (None, None, False, 60),
        "tidy": ("sonnet", None, False, 30),
        "suite": ("haiku", None, True, 60),
        "describe": ("haiku", None, True, 10),
    }
    assert steps["tidy"]["limits"]["usd"] == 5
    assert "skill" not in steps["review"] and "skill" not in steps["page-check"]
    # `tests` lets one command run as long as a test suite: a script that hangs would use up the step.
    assert steps["page-check"]["grants"] == ["python", "node"]
    assert steps["page-check"]["changes_files"] is False
    assert steps["page-check"]["when"] == {"value": "review.page_check", "in": ["needed"]}
    assert steps["review"]["changes_files"] is False
    assert steps["review"]["guard"]["when"] == {"verdict": ["clean", "fix"]}
    assert steps["review"]["findings"] == steps["page-check"]["findings"] == "findings"
    assert steps["review"]["output"]["required"] == [
        "verdict",
        "findings",
        "tidy_ups",
        "brief",
        "page_check",
        "head",
        "note",
        "questions",
    ]
    assert steps["fix"]["output"]["properties"]["outcome"]["enum"] == [
        "fixed",
        "partial",
        "needs_info",
    ]
    assert "pages" in steps["fix"]["output"]["required"]
    assert steps["tidy"]["settles"] == {"findings": "review", "from": "answers"}
    assert steps["tidy"]["when"] == {"value": "review.tidy_ups", "in": ["some"]}
    assert steps["merge"]["reviewed"] == ["review.verdict", "page-check.verdict"]
    assert steps["merge"]["tested"] == "suite.outcome"


@FOLDERS
@pytest.mark.parametrize("name", BOTH)
def test_the_gates_and_the_note_of_what_still_blocks(folder: Path, name: str) -> None:
    steps = steps_of(folder / f"{name}.yaml")
    unmet = {"value": "polish.met", "in": [False]}

    assert steps["stuck-note"]["when"] == steps["overrule"]["when"] == unmet
    assert steps["stuck-note"]["note"] == (
        "{{ review.note }}\n\n{{ review.findings }}\n\n{{ page-check.findings }}"
    )
    assert steps["overrule"]["message"] == (
        "{{ task.title }}: the review still blocks after {{ polish.pass }} Passes. What becomes"
        " of the open findings?"
    )
    assert [(a["answer"], a.get("findings"), a["does"]) for a in steps["overrule"]["answers"]] == [
        ("wrong", "rejected", "Rejects the open findings and goes on to the tests and the merge."),
        (
            "defer",
            "deferred",
            "Makes a Task of each open finding and goes on to the tests and the merge.",
        ),
        ("stop", None, "Ends the Run. Nothing is merged."),
    ]
    assert steps["overrule"]["guard"] == {
        "when": {"answer": ["wrong", "defer"]},
        "otherwise": STOPPED_AT_THE_REVIEW,
    }
    assert steps["look"]["when"] == {"value": "page-check.pages", "in": ["unseen"]}
    assert steps["look"]["message"] == (
        "{{ task.title }}: the Page check could not see everything. {{ page-check.unseen }} Look"
        " yourself, then go on or stop."
    )
    assert [(a["answer"], a["does"]) for a in steps["look"]["answers"]] == [
        ("looked", "Goes on to the tests and the merge."),
        ("stop", "Ends the Run. Nothing is merged."),
    ]
    assert steps["look"]["guard"] == {
        "when": {"answer": ["looked"]},
        "otherwise": STOPPED_AT_THE_PAGES,
    }


# The tested wording of the experiments (T-1155, first Note): a change to it needs a new one.
BAR = """\
Read the code behind every finding and give it a grade:
- blocking: only one of these. Say which in `basis`.
  - wrong_behaviour: a concrete trigger, the path through code you opened, and a wrong outcome that reaches a user, an
    operator, data or a security boundary. The change causes it, worsens it or makes it newly reachable. Tracing it by
    reading is enough; "could" or "might" in any of the three is not. Lost data or a security hole blocks even if you
    could not reproduce it, as long as you can name how it would happen.
  - spec: a point of the spec that is not met. Quote it, and say what the code does instead.
  - test: a missing or empty test. Name a behaviour the spec asks for, and a wrong version of the code that would still pass.
  - unasked: something a user would notice that neither the Goal nor the criteria ask for, or that is named as out of
    scope. The fix is to remove it. Helpers, tests and documents that serve the Goal are fine.
  - rule: a broken rule of the repository whose own document says that breaking it blocks a merge. Quote the rule and name
    the changed line. Go by the rules as they were at the merge-base. Removing or weakening such a rule when the Task
    doesn't ask for it is blocking too.
  - secret: a secret or private data in the diff, always.
  The absence of a mechanism (a retry, a lock, a limit) is never a defect by itself: show what goes wrong without it.
- tidy_up: any other true finding about the change that is cheap to fix and changes no behaviour, such as a document it made
  false, a documented standard not followed or a smell.
- other: everything else.
Give every finding one state, with a one-line reason:
- open: a blocking finding or a tidy_up still to be fixed.
- fixed: you opened the code and saw that it is.
- rejected: false, something tooling already enforces, outside this work, or more than the Goal asks for. A true finding that
  is only worth naming is rejected too, with a reason that starts "Only listed".
- deferred: wrong behaviour that meets the bar above but is older than the change. Set `older` to true. Never defer a
  blocking finding, unless the user's Answer to your own question did.
If an open Task under "Open Tasks" already covers a deferred finding, put its number in `covered_by`.
The user's words below come before the spec, and the latest wins. Where they clearly allow what a finding complains of, reject
it and quote them. "Go with recommended" counts in full; silence allows nothing. Only where the finding is lost data, a security
hole or a secret, and the question the user answered didn't mention it, ask again and name the consequence.
"""

PASS_1 = """\
# In Pass 1
Look at all of these, and read the code around the diff, its callers and what else reads or writes the same data, not only the
changed lines:
1. Behaviour: inputs, states, orders of events, things that happen at the same time and failures halfway that give a wrong
   outcome.
2. The spec, point by point: what is missing, partly done or done wrongly, and what was done that nobody asked for.
3. Tests: behaviour the spec asks for that no test covers, and tests that would still pass if the code were wrong.
4. Text the change made false, and the repository's written standards and glossary.
"""

LATER_PASSES = """\
# From Pass 2 on
The work was reviewed before, and what that review found has been fixed since. Close that review. Do not review the whole work
again.
1. Settle the list. For each open finding under "Your findings so far", open the code as it is now and say whether it is fixed,
   still open, or was wrong to begin with. The fixer's word is not enough. Where the fixer disputes a finding, look at its
   evidence once and decide; if you uphold the finding, that is final.
2. Read what the fix changed: `git diff {{ review.head }}..HEAD`, with the code around it, its callers and what else reads or
   writes the same data. Look for wrong behaviour the fix brings, tests that would still pass if the code were wrong, points of
   the spec it breaks, and text it made false.
3. Where a blocking finding is in code that a fix added, first ask whether that code is needed at all. Brief the smallest way
   out: remove it, replace it with something smaller, or repair it. To undo a fix is a new commit, never a reset of the branch.
4. What you notice in code the fix did not touch is not yours to block on. The one exception is danger: a security hole, a
   crash, lost or damaged data, or a guard that was removed. Other wrong behaviour there is graded other and deferred, with
   `older` as it is. Do not raise again what was rejected or deferred, unless the fix changed it.
"""

PAGE_CHECK = """\
Check the pages that the work on the branch you are on changed, by using them in the running app as a user would. Change no files
in the repository, and nobody can answer you while you work. The work is the diff between the merge-base of this branch with the
repository's default branch and HEAD. What was asked for is below; do not look for it in an issue tracker. Another Agent reviews
the code: you are the one who sees what a user sees.
1. Before you open the diff, show each changed page at phone and at desktop size, look at the pictures, and note what each new
   control seems to do.
2. Then use the pages. Don't take the author's word for anything, and don't stop at the author's pictures: they show what the
   author thought of. Press the controls yourself, with a pointer and with the keyboard alone. Go through what a user would do
   with this change from beginning to end, also in another order, leaving halfway and coming back, and with what the page does
   when something is refused, fails or is slow. Try the sizes, the amounts and the lengths of text the brief names or a user will
   have. Where the commands you were given can't do that, write a script of your own that drives the browser, outside the
   repository.
3. Then read the diff for states you haven't seen yet, and go and see them.
Judge what you find against what was asked for below and the interface rules the repository documents. A finding is blocking only
if you saw it happen in the app, or say plainly that you only read it in the code, and only if it is one of these:
- wrong_behaviour: a concrete trigger and a wrong outcome that reaches a user or data; also a control that can't be reached or
  read, or a page that cuts off or hides what the user needs at that moment. The change causes it, worsens it or makes it newly
  reachable. "Could" or "might" is not enough.
- spec: a point of what was asked for that is not met. Quote it, and say what the page does instead.
- unasked: something a user would notice that was not asked for, or is named as out of scope.
Taste never blocks: spacing, wording, colour or a layout you would have done otherwise is only listed.
In each finding say what you did, what happened, and what should happen instead. In `checked`, say in a few lines what you used
and found right, and what you did not try.
"""

FIX = """\
A review of the work on the branch you are on found what the briefs below list. Fix every item on this branch, and nothing else.
Where both briefs name the same fault, it is one item. Remove the wrong outcome in the smallest way: add no mechanism the item
doesn't ask for. If an item is wrong, or its fix would go beyond the Goal or into what is out of scope, leave it and say
"disputed" with your evidence. If the next review upholds it, fix it then, or ask if the fix would break or exceed the spec.
If you changed a page, look at it yourself, leave the app built, and put the commands that show it in `pages`.
In `summary`, name every item by its number, as fixed or disputed, with what you did or why not.
"""

TIDY = """\
The review of this branch is over. Its list below still has tidy-ups that are open. Fix those, and nothing else. Nobody reviews
what you do here, so change only documents, comments, tests and names, never behaviour. If a tidy-up can't be done that way, or is
wrong, leave it and return it as disputed, with the reason. Return one entry in `answers` for each open tidy-up, by its number.
Run the tests your change affects, and commit.
"""


@FOLDERS
@pytest.mark.parametrize("name", BOTH)
def test_the_prompts_hold_the_tested_wording_and_what_each_step_is_given(
    folder: Path, name: str
) -> None:
    steps = steps_of(folder / f"{name}.yaml")
    prompts = {key: spaced(steps[key]["prompt"]) for key in ("review", "page-check", "fix", "tidy")}

    for words in (PASS_1, LATER_PASSES, BAR):
        assert spaced(words) in prompts["review"]
    assert "`CLAUDE.md` and `AGENTS.md`, at the root and in each directory" in prompts["review"]
    assert "run no review skill, even where these documents ask for one." in prompts["review"]
    assert spaced(PAGE_CHECK) in prompts["page-check"]
    assert spaced(FIX) in prompts["fix"]
    assert spaced(TIDY) in prompts["tidy"]
    assert "Show the pages the way the repository documents." in prompts["page-check"]
    for key in ("review", "page-check", "fix"):
        assert "{{ task }}" in prompts[key]
        assert "{{ your_words }}" in prompts[key]
        assert ("{{ brief.brief }}" in prompts[key]) == (name == "small")
    assert "{{ implement.pages }}" in prompts["page-check"]
    assert "{{ fix.pages }}" in prompts["page-check"]
    assert "{{ review.brief }}" in prompts["fix"] and "{{ page-check.brief }}" in prompts["fix"]
    assert ('With no "Out of scope" in it' in prompts["review"]) == (name == "trivial")
    assert "preview.sh" not in (folder / f"{name}.yaml").read_text()


@FOLDERS
@pytest.mark.parametrize("name", BOTH)
def test_the_suite_the_description_and_the_browser_grant(folder: Path, name: str) -> None:
    text = (folder / f"{name}.yaml").read_text()
    steps = steps_of(folder / f"{name}.yaml")

    assert (
        "Return passed only if everything the repository documents as its tests ran and none"
        " failed twice. If a part could not run, return not_run and name it. A test that skips itself"
        " and gives its reason, as one that needs a login or a program this machine lacks may do, is"
        " not a part that could not run: name it in `summary` with its reason. A part in which every"
        " test skipped itself did not run."
    ) in spaced(steps["suite"]["prompt"])
    assert (
        "going by the list of findings in History (the last list of each review and Page check):"
        " what blocked and was fixed, what was deferred, and what the user overruled."
    ) in spaced(steps["describe"]["prompt"])
    assert "  # browser:\n  #   read: " in text
    assert "your repository's own way of showing its pages reads or reaches" in text
    assert "browser" not in yaml.safe_load(text)["grants"]


# --- The Runs ---------------------------------------------------------------------------------


@pytest.fixture
def gearbox(client: TestClient, git: FakeGit, tmp_path: Path) -> dict:
    repository = tmp_path / "gearbox"
    git.make_repository(repository)
    (repository / "Makefile").write_text("check:\n\tgo test ./...\n")
    git.commits_on_add = True
    return updated(
        client, make_project(client, repository, "gearbox")["id"], parallel_sessions=True
    )


def installed_in(workflows: Path, name: str, text: str | None = None) -> None:
    text = text or (WORKFLOWS / f"{name}.yaml").read_text()
    write_workflow(workflows, name, text.replace("projects: [cdeck]", "projects: [gearbox]"))


def script(claude: Path, *results: dict) -> None:
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in results
        ],
    )


def start(
    client: TestClient, claude: Path, project: dict, name: str, *results: dict
) -> tuple[dict, dict]:
    """A Run of `name`, carried to where it first stops after its own first Gate; `results` are
    what the Agents from `implement` on return."""
    task = make_task(client, project["id"], "Shift sooner")
    script(claude, *([brief()] if name == "small" else []), *results)
    run = dispatched(client, task["id"], name)
    if name == "small":
        at_a_gate(client, run["id"])
        assert answer(client, run["id"], "go").status_code == 200
    return task, finished(client, run["id"])


def go_on(client: TestClient, run: dict, text: str) -> dict:
    assert run["state"] == "at_gate", run
    assert answer(client, run["id"], text).status_code == 200
    return finished(client, run["id"])


def shape(run: dict, *keys: str) -> list[tuple[str, int | None, str]]:
    return [(s["key"], s["pass_number"], s["state"]) for s in run["steps"] if s["key"] in keys]


def prompts_of(claude: Path, name: str) -> list[str]:
    """The prompts of the Agents from `implement` on."""
    return [c["stdin"] for c in stand_in_claude.calls(claude)][1 if name == "small" else 0 :]


def states(run: dict) -> dict[tuple[str, int], str]:
    return {
        (one["step_key"], f["number"]): f["state"]
        for one in run["findings"]
        for f in one["findings"]
    }


def ready(run: dict) -> bool:
    assert run["state"] == "completed", run
    return run["merge_verdict"]["ready"]


LOOP = ("review", "page-check", "fix")
AFTER = ("stuck-note", "overrule", "look", "tidy")


@pytest.mark.parametrize("name", BOTH)
def test_a_clean_run_is_ready_and_asks_nothing_on_the_way(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, name: str
) -> None:
    installed_in(workflows, name)

    _, run = start(client, claude, gearbox, name, built(), reviewed(), SUITE, DESCRIBED)

    assert ready(run), run["merge_verdict"]
    assert run["merge_verdict"]["reviews"][1]["why"] == "never_ran"
    assert shape(run, *LOOP) == [
        ("review", 1, "succeeded"),
        ("page-check", 1, "skipped"),
        ("fix", 1, "skipped"),
    ]
    assert [took(run)[k] for k in AFTER] == ["skipped"] * 4
    assert took(run)["merge"] == "skipped"  # no GitHub, and the verdict is given all the same
    assert [s["key"] for s in run["steps"] if s["type"] == "gate"] == [
        *(["approve"] if name == "small" else []),
        "overrule",
        "look",
    ]


@pytest.mark.parametrize("name", BOTH)
def test_what_blocks_is_fixed_and_pass_2_settles_it(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, name: str
) -> None:
    installed_in(workflows, name)
    first = reviewed("fix", page_check="needed", head="1" * 40)
    seen = page_checked("fix")
    second = reviewed("clean", finding(state="fixed"), page_check="needed")
    seen_again = page_checked("clean", finding(title="The button is hidden", state="fixed"))

    _, run = start(
        client,
        claude,
        gearbox,
        name,
        built(pages="make show-settings"),
        first,
        seen,
        fixed(pages="make show-dialog"),
        second,
        seen_again,
        SUITE,
        DESCRIBED,
    )

    assert ready(run), run["merge_verdict"]
    assert shape(run, *LOOP) == [
        ("review", 1, "succeeded"),
        ("page-check", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("page-check", 2, "succeeded"),
        ("fix", 2, "skipped"),
    ]
    assert set(states(run).values()) == {"fixed"}
    _, review_1, check_1, fix, review_2, check_2, *_ = prompts_of(claude, name)
    assert "This is\nPass 1" in review_1 or "Pass 1 of at most 3" in spaced(review_1)
    assert "make show-settings" in check_1
    assert first["brief"] in fix and seen["brief"] in fix
    assert f"git diff {'1' * 40}..HEAD" in spaced(review_2)
    assert "#1 blocking, open: Total is wrong" in review_2
    assert "Fixed parse()." in review_2
    assert "fix, seen" in review_2
    assert "#1 blocking, open: The button is hidden" in check_2
    assert "make show-dialog" in check_2
    assert all("{{" not in p for p in prompts_of(claude, name))


@pytest.mark.parametrize("name", BOTH)
def test_a_page_check_that_blocked_keeps_the_loop_open_though_no_new_one_is_asked_for(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, name: str
) -> None:
    installed_in(workflows, name)
    again = reviewed("clean")

    _, run = start(
        client,
        claude,
        gearbox,
        name,
        built(),
        reviewed("clean", page_check="needed"),
        page_checked("fix"),
        fixed(),
        again,
        fixed(),
        again,
    )

    assert run["state"] == "at_gate"
    assert run["gate"]["step_key"] == "overrule"
    assert [f["title"] for f in run["gate"]["findings"]["listed"]] == ["The button is hidden"]


def still_blocking(client: TestClient, claude: Path, project: dict, name: str) -> tuple[dict, dict]:
    last = reviewed("fix", note="Both fixes left it wrong.")
    return start(
        client,
        claude,
        project,
        name,
        built(),
        reviewed("fix"),
        fixed("partial"),
        reviewed("fix"),
        fixed(),
        last,
        SUITE,
        DESCRIBED,
    )


@pytest.mark.parametrize("name", BOTH)
def test_what_still_blocks_after_pass_3_is_noted_and_waits_for_you(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, name: str
) -> None:
    installed_in(workflows, name)

    task, run = still_blocking(client, claude, gearbox, name)

    assert run["state"] == "at_gate"
    assert run["gate"]["step_key"] == "overrule"
    assert shape(run, "review", "fix") == [
        ("review", 1, "succeeded"),
        ("fix", 1, "succeeded"),
        ("review", 2, "succeeded"),
        ("fix", 2, "succeeded"),
        ("review", 3, "succeeded"),
        ("fix", 3, "skipped"),
    ]
    assert "after 3 Passes" in run["gate"]["message"]
    [note] = [n["text"] for n in notes_of(client, task["id"]) if "Both fixes" in n["text"]]
    assert "#1 blocking, open: Total is wrong" in note


@pytest.mark.parametrize("text, state", [("wrong", "rejected"), ("defer", "deferred")])
@pytest.mark.parametrize("name", BOTH)
def test_overruling_what_blocks_goes_on_to_the_suite_and_the_run_is_ready(
    client: TestClient,
    claude: Path,
    workflows: Path,
    gearbox: dict,
    name: str,
    text: str,
    state: str,
) -> None:
    installed_in(workflows, name)
    task, waiting = still_blocking(client, claude, gearbox, name)

    run = go_on(client, waiting, text)

    assert ready(run), run["merge_verdict"]
    assert run["merge_verdict"]["reviews"][0]["why"] == "overruled"
    assert run["merge_verdict"]["findings"]["overruled"] == 1
    assert (took(run)["suite"], took(run)["merge"]) == ("succeeded", "skipped")
    assert states(run) == {("review", 1): state}
    tasks = [f.get("task") for one in run["findings"] for f in one["findings"]]
    assert (tasks[0] is not None) == (text == "defer")


@pytest.mark.parametrize("name", BOTH)
def test_stopping_at_the_review_merges_nothing_and_is_not_ready(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, name: str
) -> None:
    installed_in(workflows, name)
    _, waiting = still_blocking(client, claude, gearbox, name)

    run = go_on(client, waiting, "stop")

    assert not ready(run)
    assert run["merge_verdict"]["reason"] == STOPPED_AT_THE_REVIEW
    assert run["merge_verdict"]["ended_by_answer"] is True
    assert [took(run)[k] for k in ("suite", "describe", "merge")] == ["skipped"] * 3
    assert states(run) == {("review", 1): "open"}


@pytest.mark.parametrize("text", ["wrong", "defer", "stop"])
def test_your_answer_counts_where_a_last_review_blocks_with_no_open_finding(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, text: str
) -> None:
    installed_in(workflows, "trivial")
    last = reviewed("fix", finding(state="fixed"), note="It still looks wrong.")
    first = (built(), reviewed("fix"), fixed("partial"), reviewed("fix"), fixed(), last)
    _, waiting = start(client, claude, gearbox, "trivial", *first, SUITE, DESCRIBED)
    assert waiting["gate"]["step_key"] == "overrule"
    assert waiting["gate"]["findings"]["listed"] == []

    run = go_on(client, waiting, text)

    assert ready(run) == (text != "stop"), run["merge_verdict"]
    why = run["merge_verdict"]["reviews"][0]["why"]
    assert why == ("not_said" if text == "stop" else "overruled")


@pytest.mark.parametrize("text", ["looked", "stop"])
@pytest.mark.parametrize("name", BOTH)
def test_an_unseen_page_spends_no_fix_and_waits_for_you_to_look(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, name: str, text: str
) -> None:
    installed_in(workflows, name)
    unseen = page_checked(pages="unseen", unseen="The admin page needs a login.")
    _, waiting = start(
        client,
        claude,
        gearbox,
        name,
        built(),
        reviewed(page_check="needed"),
        unseen,
        SUITE,
        DESCRIBED,
    )
    assert waiting["gate"]["step_key"] == "look"
    assert "The admin page needs a login." in waiting["gate"]["message"]
    assert shape(waiting, "fix") == [("fix", 1, "skipped")]

    run = go_on(client, waiting, text)

    if text == "looked":
        assert ready(run), run["merge_verdict"]
        assert took(run)["suite"] == "succeeded"
    else:
        assert not ready(run)
        assert run["merge_verdict"]["reason"] == STOPPED_AT_THE_PAGES
        assert run["merge_verdict"]["ended_by_answer"] is True
        assert took(run)["suite"] == "skipped"


@pytest.mark.parametrize("name", BOTH)
def test_tidy_ups_alone_are_fixed_without_another_review(
    client: TestClient,
    git: FakeGit,
    claude: Path,
    workflows: Path,
    gearbox: dict,
    name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installed_in(workflows, name)
    commits_in(client, git, monkeypatch, "implement", "tidy")
    review = reviewed("clean", finding(1, **TIDY_UP), tidy_ups="some")

    _, run = start(
        client,
        claude,
        gearbox,
        name,
        built(),
        review,
        tidied((1, "fixed")),
        SUITE,
        DESCRIBED,
    )

    assert ready(run), run["merge_verdict"]
    assert shape(run, "review", "fix", "tidy") == [
        ("review", 1, "succeeded"),
        ("fix", 1, "skipped"),
        ("tidy", None, "succeeded"),
    ]
    assert states(run) == {("review", 1): "fixed"}
    assert run["merge_verdict"]["test"]["holds"] is True
    assert run["merge_verdict"]["commits_since_review"]  # the tidy-up fix is not reviewed
    assert "#1 tidy_up, open: The README is stale" in prompts_of(claude, name)[2]


# --- Leaving steps out ------------------------------------------------------------------------


def without_an_interface(document: dict) -> None:
    steps = {s["id"]: s for s in document["steps"]}
    polish = steps["polish"]
    polish["until"] = polish["until"][:1]
    polish["steps"] = [s for s in polish["steps"] if s["id"] != "page-check"]
    review, fix = polish["steps"]
    cut(
        review,
        "## What the last Page check returned\n{{ page-check.verdict }}, {{ page-check.pages }}\n",
    )
    cut(fix, "## Brief of the Page check\n{{ page-check.brief }}\n")
    steps["stuck-note"]["note"] = "{{ review.note }}\n\n{{ review.findings }}"
    steps["merge"]["reviewed"] = "review.verdict"
    document["steps"] = [s for s in document["steps"] if s["id"] != "look"]


def without_tests(document: dict) -> None:
    steps = {s["id"]: s for s in document["steps"]}
    del steps["merge"]["tested"]
    steps["report-merged"]["message"] = "Implement {{ implement.outcome }}."
    document["steps"] = [s for s in document["steps"] if s["id"] != "suite"]


def cut(step: dict, part: str) -> None:
    assert part in step["prompt"]
    step["prompt"] = step["prompt"].replace(part, "")


@pytest.mark.parametrize("name", BOTH)
def test_the_file_without_an_interface_or_tests_is_valid_and_ends_ready(
    client: TestClient, claude: Path, workflows: Path, gearbox: dict, name: str
) -> None:
    document, problem = files.load((WORKFLOWS / f"{name}.yaml").read_text())  # keeps `no` as text
    assert problem is None
    without_an_interface(document)
    without_tests(document)
    document["projects"] = ["gearbox"]
    installed_in(workflows, name, yaml.safe_dump(document, sort_keys=False, width=1000))

    _, run = start(client, claude, gearbox, name, built(), reviewed(), DESCRIBED)

    assert ready(run), run["merge_verdict"]
    assert run["merge_verdict"]["test"] is None
    assert [r["step"] for r in run["merge_verdict"]["reviews"]] == ["review"]
    assert not {"page-check", "look", "suite"} & set(took(run))
