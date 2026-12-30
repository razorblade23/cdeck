"""Whether a Run is ready to merge (ADR-0073): the `reviewed` and `tested` keys of a Merge step,
and the verdict the Run stores. A Project with no tests of its own and a layout of its own: the
Steps have other names than cdeck's, and most tests run it with and without GitHub.
"""

from pathlib import Path

import pytest
import yaml
from fake_git import FakeGit
from fake_github import FakeGitHub
from fastapi.testclient import TestClient
from run_helpers import dispatched, get_run, retry_run
from test_combine_steps import ended, step_of
from test_findings import finding
from test_gate_steps import answer
from test_join_steps import settle
from test_merge_steps import kinds, task_of
from test_repeat_steps import returns
from test_sync import REPO
from test_tasks import make_task
from workflow_helpers import listed, write_workflow
from worktree_helpers import updated

pytestmark = [
    pytest.mark.parallel_sessions(repo=True),
    pytest.mark.usefixtures("no_ci_is_found_at_once", "agent_commits"),
]


@pytest.fixture
def check(client: TestClient, project: dict, workflows: Path):
    """The listing entry of a file of these Steps, in a Project that has Parallel Sessions."""
    task = make_task(client, project["id"])

    def entry_of(steps: list[dict], version: int = 2) -> dict:
        write_workflow(workflows, "flow", flow(steps, version))
        [entry] = listed(client, task["id"])
        return entry

    return entry_of


def build(**more) -> dict:
    return {"id": "craft", "type": "agent", "prompt": "Craft it.", **more}


def looked(step_id: str = "look", **more) -> dict:
    return {
        "id": step_id,
        "type": "agent",
        "changes_files": False,
        "prompt": "Look.",
        "findings": "list",
        "output": {
            "type": "object",
            "required": ["verdict", "list"],
            "properties": {
                "verdict": {"type": "string", "enum": ["clean", "fix"]},
                "list": {"type": "array"},
            },
        },
        **more,
    }


def proves(changes_files: bool = False, **more) -> dict:
    return {
        "id": "prove",
        "type": "agent",
        "changes_files": changes_files,
        "prompt": "Prove it.",
        "output": {
            "type": "object",
            "required": ["result"],
            "properties": {"result": {"type": "string", "enum": ["passed", "failed", "not_run"]}},
        },
        **more,
    }


BUILT = {"ok": True}
UI = {
    "type": "object",
    "required": ["ui"],
    "properties": {"ui": {"type": "string", "enum": ["yes", "no"]}},
}
CLEAN = {"verdict": "clean", "list": []}
PASSED = {"result": "passed"}
HOLD = {"id": "hold", "type": "gate", "message": "Go on?", "answers": ["go"]}
KEYS = {"reviewed": "look.verdict", "tested": "prove.result"}


def merge(**more) -> dict:
    return {"id": "ship", "type": "merge", **more}


def flow(steps: list[dict], version: int = 2) -> str:
    return yaml.safe_dump({"version": version, "projects": ["alpha"], "steps": steps})


class Ran:
    def __init__(self, client, git, github, project, claude, task, run) -> None:
        self.client, self.git, self.github, self.claude = client, git, github, claude
        self.project, self.task, self.run = project, task, run
        self.branch: str | None = None

    @property
    def worktree(self) -> Path:
        return Path(task_of(self.client, self.task)["worktree_path"])

    @property
    def head(self) -> str:
        branch = task_of(self.client, self.task)["worktree_branch"] or self.branch
        self.branch = branch
        return self.git.branches_of(Path(self.project["working_dir"]))[branch]

    def go(self, word: str = "go") -> dict:
        settle(self.client, self.run["id"], "at_gate")
        assert answer(self.client, self.run["id"], word).status_code == 200
        return ended(self.client, self.run["id"])


@pytest.fixture
def start(
    client: TestClient,
    git: FakeGit,
    github: FakeGitHub,
    project: dict,
    workflows: Path,
    claude: Path,
):
    """Dispatch a Workflow of these Steps, whose Agent steps return `outputs` in turn."""

    def started(steps: list[dict], *outputs: dict, repo: bool = True, **settings) -> Ran:
        git.agent_commits = True  # each Agent step that changes files commits
        github.add_repo(REPO)
        values = {"merge_without_you": True} if repo else {"github_repo": None}
        values.update(settings)
        found = updated(client, project["id"], **values)
        write_workflow(workflows, "flow", flow(steps))
        returns(claude, *outputs)
        task = make_task(client, project["id"], "the work")
        run = dispatched(client, task["id"], "flow")
        return Ran(client, git, github, found, claude, task, run)

    return started


def standard(**keys) -> list[dict]:
    return [build(), looked(), proves(), merge(**keys)]


def verdict(run: dict) -> dict:
    assert run["merge_verdict"] is not None, run
    return run["merge_verdict"]


# --- The file ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "keys",
    [
        {},
        KEYS,
        {"reviewed": ["look.verdict", "pages.verdict"]},
        {"reviewed": {"value": "look.verdict", "in": ["fix"]}},
        {"tested": {"value": "prove.result", "in": ["passed", "not_run"]}},
    ],
)
def test_a_merge_step_may_name_its_review_and_test_steps(check, keys: dict) -> None:
    for version in (1, 2):
        steps = [build(), looked(), looked("pages"), proves(), merge(**keys)]
        assert check(steps, version)["usable"] is True


@pytest.mark.parametrize(
    ("keys", "said"),
    [
        ({"reviewed": "gone.verdict"}, "'gone' is no Agent or Model step that comes before it"),
        ({"reviewed": "hold.answer"}, "'hold' is no Agent or Model step"),
        ({"tested": "gone.result"}, "'gone' is no Agent step that comes before it"),
        ({"reviewed": "look.other"}, "no `enum` field"),
        ({"reviewed": "look.list"}, "no `enum` field"),
        ({"reviewed": "prove.result"}, "the word 'clean'"),
        ({"tested": "look.verdict"}, "the word 'passed'"),
        ({"tested": {"value": "prove.result", "in": ["ok"]}}, "the word 'ok'"),
        ({"reviewed": ["look.verdict", "prove.result"]}, "the word 'clean'"),
        ({"reviewed": []}, "reviewed"),
        ({"reviewed": "look"}, "reviewed"),
        ({"tested": ["prove.result"]}, "tested"),
        ({"tested": {"value": "prove.result"}}, "tested"),
        ({"reviewed": {"value": "look.verdict", "in": ["clean"], "of": 1}}, "reviewed"),
    ],
)
def test_wrong_use_is_refused_with_a_reason(check, keys: dict, said: str) -> None:
    entry = check([build(), looked(), proves(), HOLD, merge(**keys)])

    assert entry["usable"] is False
    assert said in entry["unusable_reason"]


def test_a_step_after_the_merge_step_is_not_one_it_may_name(check) -> None:
    tell = {"id": "tell", "type": "notify", "message": "Done."}

    entry = check([build(), merge(reviewed="tell.verdict"), tell])

    assert "comes before it" in entry["unusable_reason"]


# --- At the Merge step ------------------------------------------------------------------------


def test_a_run_whose_review_and_test_hold_is_ready_and_merges(start) -> None:
    ran = start(standard(**KEYS), BUILT, CLEAN, PASSED)

    done = ended(ran.client, ran.run["id"])

    assert step_of(done, "ship")["state"] == "succeeded", done
    found = verdict(done)
    assert (found["ready"], found["code"], found["reason"]) == (True, None, None)
    assert found["commit"] == step_of(done, "ship")["output"]["head"]
    assert found["reviews"] == [
        {"step": "look", "field": "verdict", "value": "clean", "holds": True, "why": "said"}
    ]
    assert found["test"]["holds"] is True
    assert found["test"]["commit"] == found["commit"]
    assert (found["verify"], found["commits_since_review"]) == ("none", [])
    assert found["changed_files"] is True
    assert found["ended_by_answer"] is False


def test_a_file_without_the_keys_merges_as_before_and_says_that_it_names_neither(start) -> None:
    ran = start(standard(), BUILT, {"verdict": "fix", "list": []}, {"result": "failed"})

    done = ended(ran.client, ran.run["id"])

    assert step_of(done, "ship")["state"] == "succeeded", done
    found = verdict(done)
    assert (found["ready"], found["reviews"], found["test"]) == (True, None, None)
    assert found["commits_since_review"] is None


def test_a_project_with_no_tests_may_leave_tested_out(start) -> None:
    ran = start([build(), looked(), merge(reviewed="look.verdict")], BUILT, CLEAN)

    found = verdict(ended(ran.client, ran.run["id"]))

    assert (found["ready"], found["test"]) == (True, None)


def test_a_review_that_still_blocks_fails_the_step_and_merges_nothing(start) -> None:
    said = {"verdict": "fix", "list": [finding(1)]}
    ran = start(standard(**KEYS), BUILT, said, PASSED)

    done = ended(ran.client, ran.run["id"])

    step = step_of(done, "ship")
    assert (step["state"], step["failure_reason"]) == ("failed", "merge_not_reviewed")
    assert "`look.verdict` is `fix`, with 1 blocking finding still open." in step["failure_message"]
    assert ran.github.writes == []  # nothing is pushed either
    found = verdict(done)
    assert (found["ready"], found["code"]) == (False, "merge_not_reviewed")
    assert found["reason"] == step["failure_message"]
    assert found["findings"]["open"] == 1
    assert found["reviews"][0]["why"] == "not_said"


def test_a_verdict_with_nothing_left_blocking_and_nothing_overruled_does_not_hold(start) -> None:
    said = {"verdict": "fix", "list": [finding(1, state="fixed")]}
    ran = start(standard(**KEYS), BUILT, said, PASSED)

    done = ended(ran.client, ran.run["id"])

    assert step_of(done, "ship")["failure_reason"] == "merge_not_reviewed"


def test_every_step_of_a_list_has_to_hold(start) -> None:
    steps = [
        build(),
        looked(),
        looked("pages"),
        proves(),
        merge(reviewed=["look.verdict", "pages.verdict"]),
    ]
    ran = start(steps, BUILT, CLEAN, {"verdict": "fix", "list": []}, PASSED)

    done = ended(ran.client, ran.run["id"])

    assert step_of(done, "ship")["failure_reason"] == "merge_not_reviewed"
    assert [r["holds"] for r in verdict(done)["reviews"]] == [True, False]


def test_a_step_that_never_had_to_run_holds(start) -> None:
    pages = looked("pages", when={"value": "craft.ui", "in": ["yes"]})
    craft = build(output=UI)
    steps = [craft, looked(), pages, merge(reviewed=["look.verdict", "pages.verdict"])]
    ran = start(steps, {"ui": "no"}, CLEAN)

    done = ended(ran.client, ran.run["id"])

    found = verdict(done)
    assert found["ready"] is True, done
    assert [(r["why"], r["value"]) for r in found["reviews"]] == [
        ("said", "clean"),
        ("never_ran", None),
    ]


def test_other_words_are_named_by_the_file(start) -> None:
    keys = {
        "reviewed": {"value": "look.verdict", "in": ["fix"]},
        "tested": {"value": "prove.result", "in": ["not_run"]},
    }
    ran = start(standard(**keys), BUILT, {"verdict": "fix", "list": []}, {"result": "not_run"})

    assert verdict(ended(ran.client, ran.run["id"]))["ready"] is True


def test_what_you_overruled_at_a_gate_holds_the_review(start) -> None:
    gate = {
        "id": "overrule",
        "type": "gate",
        "message": "Still blocked.",
        "answers": [{"answer": "wrong", "findings": "rejected"}, "stop"],
    }
    steps = [build(), looked(), gate, proves(), merge(**KEYS)]
    ran = start(steps, BUILT, {"verdict": "fix", "list": [finding(1)]}, PASSED)

    done = ran.go("wrong")

    assert step_of(done, "ship")["state"] == "succeeded", done
    found = verdict(done)
    assert (found["ready"], found["reviews"][0]["why"]) == (True, "overruled")
    assert found["findings"] == {
        "open": 0,
        "fixed": 0,
        "rejected": 1,
        "deferred": 0,
        "overruled": 1,
    }


def test_a_suite_that_did_not_pass_fails_the_step(start) -> None:
    ran = start(standard(**KEYS), BUILT, CLEAN, {"result": "not_run"})

    done = ended(ran.client, ran.run["id"])

    step = step_of(done, "ship")
    assert step["failure_reason"] == "merge_not_tested"
    assert "`prove.result` is `not_run`." in step["failure_message"]
    assert ran.github.writes == []


def test_a_commit_the_suite_step_made_was_not_tested(start) -> None:
    steps = [build(), looked(), proves(changes_files=True), merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, PASSED)

    done = ended(ran.client, ran.run["id"])

    step = step_of(done, "ship")
    assert step["failure_reason"] == "merge_not_tested", done
    assert "did not test" in step["failure_message"]
    assert verdict(done)["test"]["commit"] is None
    assert "merge" not in kinds(ran.github)


def test_a_commit_made_in_a_session_after_the_suite_is_not_tested_also_after_a_retry(
    start,
) -> None:
    steps = [build(), looked(), proves(), HOLD, merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, PASSED)
    settle(ran.client, ran.run["id"], "at_gate")
    tested = ran.head
    ran.git.commit(ran.worktree)

    done = ran.go()

    assert step_of(done, "ship")["failure_reason"] == "merge_branch_moved"
    found = verdict(done)
    assert (found["ready"], found["code"]) == (False, "merge_branch_moved")
    assert found["test"]["commit"] == tested != found["commit"]

    assert retry_run(ran.client, ran.run["id"]).status_code == 200
    done = ended(ran.client, ran.run["id"])

    assert step_of(done, "ship")["failure_reason"] == "merge_not_tested", done
    assert "merge" not in kinds(ran.github)


def test_commits_since_the_review_are_kept_and_do_not_end_readiness(start) -> None:
    tidy = {"id": "tidy", "type": "agent", "prompt": "Tidy."}
    steps = [build(), looked(), tidy, proves(), merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, BUILT, PASSED)

    found = verdict(ended(ran.client, ran.run["id"]))

    assert found["ready"] is True
    assert found["commits_since_review"]
    assert found["commits_since_review"][-1]["commit"] == found["commit"]


def test_verify_commands_that_passed_are_told(start) -> None:
    ran = start(
        [build(verify={"commands": [{"run": "true"}]}), merge()],
        BUILT,
    )

    found = verdict(ended(ran.client, ran.run["id"]))

    assert (found["ready"], found["verify"]) == (True, "passed")


# --- Where the step merges nothing anyway -----------------------------------------------------


@pytest.mark.parametrize("setting", ["no_repo", "switch_off"])
def test_a_run_that_merges_nothing_is_judged_all_the_same(start, setting: str) -> None:
    more = {"repo": False} if setting == "no_repo" else {"merge_without_you": False}
    ran = start(standard(**KEYS), BUILT, CLEAN, PASSED, **more)

    done = ended(ran.client, ran.run["id"])

    assert step_of(done, "ship")["state"] == "skipped"
    found = verdict(done)
    assert (found["ready"], found["commit"]) == (True, ran.head), found
    assert found["test"]["holds"] is True
    assert ran.github.writes == []


@pytest.mark.parametrize("repo", [True, False])
def test_a_run_that_merges_nothing_and_was_not_tested_is_not_ready(start, repo: bool) -> None:
    more = {} if repo else {"repo": False}
    ran = start(
        standard(**KEYS),
        BUILT,
        CLEAN,
        {"result": "failed"},
        merge_without_you=False,
        **more,
    )

    done = ended(ran.client, ran.run["id"])

    assert done["state"] == "completed"
    assert step_of(done, "ship")["state"] == "skipped"
    found = verdict(done)
    assert (found["ready"], found["code"]) == (False, "merge_not_tested")


@pytest.mark.parametrize("found_wrong", ["uncommitted", "conflict", "unchecked", "moved"])
def test_cdecks_own_checks_are_made_without_github(start, found_wrong: str) -> None:
    steps = [build(), looked(), proves(), HOLD, merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, PASSED, repo=False)
    settle(ran.client, ran.run["id"], "at_gate")
    branch = task_of(ran.client, ran.task)["worktree_branch"]
    repository = Path(ran.project["working_dir"]).resolve()
    if found_wrong == "uncommitted":
        (ran.worktree / "notes.txt").write_text("not committed")
    elif found_wrong == "conflict":
        ran.git.default_clashes[repository, branch] = ["a.py"]
    elif found_wrong == "unchecked":
        ran.git.default_conflict_failure = "no merge-tree"
    else:
        ran.git.commit(ran.worktree)

    done = ran.go()

    assert done["state"] == "completed"
    code = {
        "uncommitted": "merge_worktree_dirty",
        "conflict": "merge_conflict",
        "unchecked": "merge_unchecked",
        "moved": "merge_branch_moved",
    }[found_wrong]
    assert (verdict(done)["ready"], verdict(done)["code"]) == (False, code)


def test_a_default_branch_that_moved_on_without_a_conflict_is_only_told(start) -> None:
    steps = [build(), HOLD, merge()]
    ran = start(steps, BUILT, repo=False)
    settle(ran.client, ran.run["id"], "at_gate")
    ran.git.commit(Path(ran.project["working_dir"]))

    found = verdict(ran.go())

    assert (found["ready"], found["default_moved_on"]) == (True, True)


@pytest.mark.parametrize("also_uncommitted", [False, True])
def test_a_conflict_is_never_told_as_a_default_branch_that_only_moved_on(
    start, also_uncommitted: bool
) -> None:
    ran = start([build(), HOLD, merge()], BUILT, repo=False)
    settle(ran.client, ran.run["id"], "at_gate")
    repository = Path(ran.project["working_dir"])
    ran.git.commit(repository)
    branch = task_of(ran.client, ran.task)["worktree_branch"]
    ran.git.default_clashes[repository.resolve(), branch] = ["a.py"]
    if also_uncommitted:  # which is the reason given, before the Conflict
        (ran.worktree / "notes.txt").write_text("not committed")

    found = verdict(ran.go())

    assert (found["ready"], found["default_moved_on"]) == (False, None)


# --- A Run that does not reach its Merge step -------------------------------------------------


def test_a_run_a_guard_stopped_is_not_ready_with_the_guards_message(start) -> None:
    guard = {"when": {"result": ["passed"]}, "otherwise": "The suite is {{ prove.result }}."}
    steps = [build(), looked(), proves(guard=guard), merge(**KEYS)]
    ran = start(steps, BUILT, CLEAN, {"result": "failed"})

    done = ended(ran.client, ran.run["id"])

    assert done["state"] == "completed"
    found = verdict(done)
    assert (found["ready"], found["code"]) == (False, "stopped_by_guard")
    assert found["reason"] == "The suite is failed."
    assert found["commit"] == ran.head
    assert (found["changed_files"], found["ended_by_answer"]) == (True, False)
    assert found["test"]["holds"] is False


def test_a_run_your_answer_at_a_gate_ended_says_so(start) -> None:
    gate = {
        "id": "overrule",
        "type": "gate",
        "message": "Go on?",
        "answers": ["go", "stop"],
        "guard": {"when": {"answer": ["go"]}, "otherwise": "You stopped it."},
    }
    ran = start([build(), gate, merge()], BUILT)

    found = verdict(ran.go("stop"))

    assert (found["ready"], found["reason"]) == (False, "You stopped it.")
    assert found["ended_by_answer"] is True


def test_a_run_whose_condition_passes_its_merge_step_by_is_not_ready(start) -> None:
    craft = build(output=UI)
    choose = {
        "id": "choose",
        "type": "condition",
        "value": "craft.ui",
        "cases": {"yes": [merge()]},
        "otherwise": [],
    }
    ran = start([craft, choose], {"ui": "no"})

    found = verdict(ended(ran.client, ran.run["id"]))

    assert (found["ready"], found["code"]) == (False, "ended_before_merge")


def test_a_run_that_failed_before_its_merge_step_is_not_judged(start) -> None:
    ran = start(
        [build(), proves(fails_on={"result": ["failed"]}), merge()], BUILT, {"result": "failed"}
    )

    done = ended(ran.client, ran.run["id"])

    assert (done["state"], done["merge_verdict"]) == ("failed", None)


def test_a_cancelled_run_is_not_judged(start) -> None:
    ran = start([build(), HOLD, merge()], BUILT)
    settle(ran.client, ran.run["id"], "at_gate")

    assert ran.client.post(f"/api/runs/{ran.run['id']}/cancel").status_code in (200, 204)

    done = get_run(ran.client, ran.run["id"])
    assert (done["state"], done["merge_verdict"]) == ("cancelled", None)


def test_a_workflow_with_no_merge_step_is_not_judged(start) -> None:
    ran = start([build()], BUILT)

    done = ended(ran.client, ran.run["id"])

    assert (done["state"], done["merge_verdict"]) == ("completed", None)


def test_a_merge_step_that_fails_for_its_own_reasons_leaves_the_run_not_ready(start) -> None:
    ran = start([build(), merge()], BUILT)
    ran.github.refuse_merge = None
    ran.git.default_conflict_failure = "no merge-tree"

    done = ended(ran.client, ran.run["id"])

    assert step_of(done, "ship")["failure_reason"] == "merge_unchecked"
    assert (verdict(done)["ready"], verdict(done)["code"]) == (False, "merge_unchecked")


def test_a_retry_judges_anew(start) -> None:
    ran = start([build(), merge()], BUILT)
    ran.git.default_conflict_failure = "no merge-tree"
    ended(ran.client, ran.run["id"])
    ran.git.default_conflict_failure = None

    assert retry_run(ran.client, ran.run["id"]).status_code == 200
    done = ended(ran.client, ran.run["id"])

    assert step_of(done, "ship")["state"] == "succeeded", done
    assert verdict(done)["ready"] is True
