"""`{{ history }}`: what the Runs of a Task have done so far, as a Step's text is given it."""

from pathlib import Path

import pytest
import yaml
from fake_git import FakeGit
from fastapi.testclient import TestClient
from run_helpers import dispatched, finished
from sqlmodel import Session
from test_asking import answer as answer_questions
from test_combine_steps import LINK, combining_with_a_cancelled_first_child
from test_delegate_steps import children_of
from test_join_steps import settle
from test_projects import make_project
from test_repeat_steps import needs_fix, prompts, repeat, returns, run_of
from test_tasks import make_task
from test_verify_steps import NOT_BAD, WORK, flow, gives, part, plays, run_flow
from workflow_helpers import listed, write_workflow

from cdeck.git import GitCli
from cdeck.workflows import context
from cdeck.workflows import history as history_module
from cdeck.workflows.history import NOTHING, history
from cdeck.workflows.models import Attempt, Run, Step

SHOW = "  - {id: show, type: gate, message: '{{ history }}', answers: [done]}\n"


def agent(step_id: str, prompt: str = "Do it.", **more) -> dict:
    return {"id": step_id, "type": "agent", "changes_files": False, "prompt": prompt, **more}


REPORT = agent("report", "BEGIN\n{{ history }}\nEND")


def told(claude: Path) -> str:
    """The history the last Agent step was given."""
    return prompts(claude)[-1].split("BEGIN\n", 1)[1].rsplit("\nEND", 1)[0]


def in_order(text: str, *parts: str) -> None:
    at = 0
    for part_ in parts:
        found = text.find(part_, at)
        assert found >= 0, f"{part_!r} is not after position {at} of:\n{text}"
        at = found + len(part_)


# --- Real Runs --------------------------------------------------------------------------------


def test_every_pass_of_a_repeat_is_told_with_its_outputs_and_the_step_itself_is_not(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(
        claude,
        needs_fix("Name {{ task }} better."),
        {"note": "Renamed."},
        {"verdict": "clean", "brief": "all good"},
        {},
    )

    run = run_of(client, tmp_path, workflows, [repeat(), REPORT])

    assert run["state"] == "completed", run
    text = told(claude)
    in_order(
        text,
        "## This Run: flow",
        "### Step polish (repeat): succeeded",
        "pass:\n2\nmet:\ntrue",
        "### Step review (agent), Pass 1: succeeded",
        "verdict:\nfix\nbrief:\nName {{ task }} better.",
        "### Step fix (agent), Pass 1: succeeded",
        "note:\nRenamed.",
        "### Step review (agent), Pass 2: succeeded",
        "brief:\nall good",
        "### Step fix (agent), Pass 2: skipped",
    )
    assert "Step report" not in text
    assert str(tmp_path) not in text


def test_the_first_step_is_told_that_nothing_has_been_done_and_any_text_may_name_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, {})
    steps = [REPORT, {"id": "tell", "type": "notify", "message": "{{ history }}"}]

    run = run_of(client, tmp_path, workflows, steps)

    assert run["state"] == "completed", run
    assert told(claude) == NOTHING


def test_a_guards_message_may_name_it_and_does_not_fail_the_step(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    check = agent(
        "check",
        output={
            "type": "object",
            "required": ["ok"],
            "properties": {"ok": {"type": "string", "enum": ["yes", "no"]}},
        },
        guard={"when": {"ok": ["yes"]}, "otherwise": "{{ history }}"},
    )
    returns(claude, {"ok": "no"})

    run = run_of(client, tmp_path, workflows, [check])

    assert run["state"] == "completed", run
    assert "### Step check (agent): succeeded\nok:\nno" in run["steps"][0]["guard_message"]


def test_it_is_worked_out_only_where_a_text_names_it(
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_: object) -> str:
        raise AssertionError("history was worked out")

    monkeypatch.setattr(context, "history", fail)
    returns(claude, {}, {})

    run = run_of(client, tmp_path, workflows, [agent("one"), agent("two")])

    assert run["state"] == "completed", run


def test_an_earlier_run_is_told_first_marked_with_how_it_ended_and_why_a_step_failed(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    output = {"type": "object", "required": ["note"], "properties": {"note": {"type": "string"}}}
    write_workflow(
        workflows,
        "first",
        flow_of([agent("try", output=output)], name="First go"),
    )
    write_workflow(workflows, "second", flow_of([REPORT], name="Second go"))
    returns(claude, {"wrong": 1})
    failed = finished(client, dispatched(client, task["id"], "first")["id"])
    assert failed["state"] == "failed", failed

    returns(claude, {})
    run = finished(client, dispatched(client, task["id"], "second")["id"])

    assert run["state"] == "completed", run
    in_order(
        told(claude),
        "## Earlier Run: First go (failed)",
        "### Step try (agent): failed",
        "Why it failed:\n" + failed["steps"][0]["failure_message"],
        "## This Run: Second go",
    )


def flow_of(steps: list[dict], name: str) -> str:
    return yaml.safe_dump({"version": 2, "name": name, "projects": ["mine"], "steps": steps})


def test_questions_and_the_users_answer_are_told(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    ask = agent(
        "ask",
        output={
            "type": "object",
            "required": ["outcome", "question"],
            "properties": {
                "outcome": {"type": "string", "enum": ["done", "blocked"]},
                "question": {"type": "string"},
            },
        },
        ask={"when": {"outcome": ["blocked"]}, "questions": "question"},
    )
    returns(claude, {"outcome": "blocked", "question": "Which colour?"})
    run = run_of(client, tmp_path, workflows, [ask, REPORT])
    assert run["state"] == "asking", run

    returns(claude, {"outcome": "done", "question": ""}, {})
    assert answer_questions(client, run, "Teal.").status_code == 200
    done = finished(client, run["id"])

    assert done["state"] == "completed", done
    in_order(told(claude), "Asked the user:\nWhich colour?", "The user answered:\nTeal.")


class TestVerify:
    @pytest.fixture
    def git(self, tmp_path: Path) -> GitCli:
        """The real git, so that what the stand-in commits is what cdeck sees."""
        return GitCli(tmp_path / "data" / "worktrees")

    def test_verify_commands_and_rounds_are_told_without_their_output(
        self,
        client: TestClient,
        tmp_path: Path,
        workflows: Path,
        codex: Path,
    ) -> None:
        plays(codex, WORK, part(gives(summary="Removed the bad file."), remove=["bad"]))
        text_ = flow(f"echo the-tail; {NOT_BAD}", "echo fine") + SHOW

        run = run_flow(client, tmp_path, workflows, text_)

        assert run["state"] == "at_gate", run
        text = run["gate"]["message"]
        in_order(
            text,
            "### Step build (agent): succeeded",
            "summary:\nBuilt the thing.",
            "Verify, Attempt 1:\nfailed\n",
            f"- `echo the-tail; {NOT_BAD}`: failed (exit code 1)\n- `echo fine`: passed",
            "Verify, Attempt 2:\npassed (round 1 of 2)\n",
            "Round summary: Removed the bad file.",
        )
        assert "\nthe-tail" not in text
        assert str(tmp_path) not in text


def test_child_runs_and_what_was_combined_and_left_out_are_told(
    client: TestClient, git: FakeGit, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    git.make_repository(tmp_path)
    git.commits_on_add = True  # each Child Run's Agent commits
    run = combining_with_a_cancelled_first_child(client, tmp_path, workflows, claude, after=SHOW)

    at_show = settle(client, run["id"], "at_gate")

    text = at_show["gate"]["message"]
    first, second, third = children_of(client, at_show)

    def heading(child: dict) -> str:
        return f"### Child Run on T-{child['task_number']} {child['task_title']} ({child['state']})"

    def entry(child: dict) -> str:
        return f"T-{child['task_number']} {child['task_title']}"

    in_order(
        text,
        "### Step hand (delegate): succeeded",
        heading(first),
        "#### Step build (agent): cancelled",
        heading(second),
        "#### Step build (agent): succeeded\nsummary:\nbuilt",
        heading(third),
        "### Step wait (join): succeeded",
        "### Step combine (combine): succeeded",
        f"combined:\n{entry(second)}\n{entry(third)}",
        f"left_out:\n{entry(first)}",
    )
    combined = text.split("### Step combine (combine)")[1]
    assert "branch:" not in combined and "tip:" not in combined
    assert "task_id" not in text and "run_id" not in text
    assert LINK  # the Join that the Child Runs were waited for with


# --- Rows as cdeck stores them ----------------------------------------------------------------


@pytest.fixture
def record(client: TestClient, tmp_path: Path):
    """Store a Completed Run of one Task with these Steps, and give the history it is told."""
    project = make_project(client, tmp_path, "mine")
    task_id = make_task(client, project["id"])["id"]

    def told_of(*steps: dict, attempts: dict[str, list[dict]] | None = None) -> str:
        with Session(client.app.state.engine) as db:
            run = Run(
                task_id=task_id,
                workflow_id="w",
                workflow_name="Work",
                workflow={},
                state="completed",
                task_title="The task",
            )
            db.add(run)
            db.flush()
            for position, fields in enumerate(steps):
                step = Step(
                    run_id=run.id,
                    position=position,
                    **{"type": "agent", "state": "succeeded", **fields},
                )
                db.add(step)
                db.flush()
                for number, more in enumerate((attempts or {}).get(step.key, []), 1):
                    db.add(
                        Attempt(step_id=step.id, number=number, directory="/x", limits={}, **more)
                    )
            db.flush()
            text = history(db, run)
            db.rollback()
            return text

    return told_of


def test_resolved_conflicts_a_skip_reason_and_a_guard_are_told(record) -> None:
    resolved = {"task_number": 4, "title": "Add a page", "files": ["a.txt"], "other_files": ["b"]}

    text = record(
        {"key": "combine", "type": "combine", "output": {"resolved": [resolved], "left_out": []}},
        {"key": "maybe", "state": "skipped", "skip_reason": "Nothing to do."},
        {"key": "stop", "guard_message": "Too big."},
        {"key": "later", "state": "waiting"},
    )

    assert "resolved:\nT-4 Add a page: a.txt; also changed b" in text
    assert "left_out" not in text
    assert "Why it was skipped:\nNothing to do." in text
    assert "Its Guard stopped the Run:\nToo big." in text
    assert "later" not in text


def test_odd_outputs_are_told_and_empty_values_left_out(record) -> None:
    text = record(
        {
            "key": "odd",
            "output": {
                "empty": "",
                "none": None,
                "nothing": [],
                "no": False,
                "zero": 0,
                "plain": ["one", "two"],
                "rows": [{"a": "é"}, {"b": 2}],
                "map": {"k": [1]},
            },
        },
        {"key": "list", "output": ["x"]},
        {"key": "text", "output": "just text"},
        {
            "key": "merge",
            "type": "combine",
            "output": {"combined": "?", "resolved": [{"title": "T"}], "left_out": [{"index": 0}]},
        },
        {"key": "checked"},
        attempts={"checked": [{"verification": {"by": "someone"}}]},
    )

    assert 'no:\nfalse\nzero:\n0\nplain:\none\ntwo\nrows:\n{"a":"é"}\n{"b":2}\nmap:' in text
    assert "empty:" not in text and "none:" not in text and "nothing:" not in text
    assert "output:\nx" in text and "output:\njust text" in text
    assert 'resolved:\n{"title":"T"}' in text
    assert "left_out:\na Child Run that is gone" in text
    assert "Verify" not in text


def test_over_the_cap_long_values_are_cut_alike_and_every_step_is_still_named(record) -> None:
    steps = [{"key": f"s{n}", "output": {"long": "x" * 30_000, "short": "ok"}} for n in range(5)]

    text = record(*steps)

    cap = history_module.MAX_HISTORY_CHARACTERS
    assert cap - 100 < len(text) <= cap
    assert all(f"### Step s{n} (agent): succeeded" in text for n in range(5))
    assert text.count("short:\nok") == 5
    lengths = {len(line) for line in text.splitlines() if line.startswith("xxx")}
    assert len(lengths) == 1
    assert f"[… cut, {30_000 - lengths.pop()} more characters]" in text


def test_with_too_many_steps_the_oldest_are_left_out_and_counted(record) -> None:
    steps = [{"key": f"{'k' * 190}{n}", "output": {"v": "y" * 100}} for n in range(400)]

    text = record(*steps)

    assert len(text) <= history_module.MAX_HISTORY_CHARACTERS
    kept = text.count("### Step ")
    assert 0 < kept < 400
    assert text.startswith(
        f"({400 - kept} of the oldest Steps are left out)\n\n## This Run: Work\n"
    )
    assert f"{'k' * 190}399 " in text and f"{'k' * 190}0 " not in text


def test_the_name_is_a_valid_reference(client: TestClient, tmp_path: Path, workflows: Path) -> None:
    task = make_task(client, make_project(client, tmp_path, "mine")["id"])
    write_workflow(workflows, "flow", flow_of([REPORT], name="Flow"))

    [entry] = listed(client, task["id"])

    assert entry["usable"] is True, entry["unusable_reason"]
