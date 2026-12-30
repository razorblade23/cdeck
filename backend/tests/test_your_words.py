"""`{{ your_words }}`: everything you said in this Run (ADR-0076). The Projects here are a plain
directory, or a bare tree with no GitHub and no tests of its own.
"""

from pathlib import Path

import pytest
import stand_in_claude
from creating_helpers import ITEMS
from fake_git import FakeGit
from fastapi.testclient import TestClient
from run_helpers import attempt_directory, dispatched, finished
from stand_in_ollama import StandInOllama
from test_asking import answer as reply
from test_delegate_steps import CHILD, PARENT, children_of, plan_then
from test_gate_steps import answer
from test_projects import make_project
from test_repeat_steps import prompts, returns
from test_tasks import make_task
from test_workflow_validation import checked
from workflow_helpers import write_workflow
from worktree_helpers import updated

from cdeck.workflows import records

ASKS = "    ask: {when: {outcome: [needs_info]}, questions: comment}\n"
OUTPUT = """\
    output:
      type: object
      required: [outcome, comment]
      properties:
        outcome: {type: string, enum: [done, needs_info]}
        comment: {type: string}
"""
BLOCK = 'prompt: "BEGIN\\n{{ your_words }}\\nEND"'
FLOW = f"""\
version: 1
projects: [mine]
steps:
  - id: plan
    type: agent
    changes_files: false
    prompt: Plan.
{OUTPUT}{ASKS}  - {{id: ok, type: gate, message: Go, answers: [go, "no"]}}
  - {{id: build, type: agent, changes_files: false, {BLOCK}}}
"""
DONE = {"outcome": "done", "comment": ""}


def asking(question: str) -> dict:
    return {"outcome": "needs_info", "comment": question}


def block(prompt: str) -> str:
    """What `{{ your_words }}` stood for in a prompt of `BLOCK`."""
    return prompt.split("BEGIN\n", 1)[1].split("\nEND", 1)[0]


def run_of(client: TestClient, tmp_path: Path, workflows: Path, text: str = FLOW) -> dict:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", text)
    task = make_task(client, project["id"], "Fix it")
    return finished(client, dispatched(client, task["id"], "flow")["id"])


def answered(client: TestClient, run: dict, text: str) -> dict:
    assert run["state"] == "asking", run
    response = reply(client, run, text)
    assert response.status_code == 200, response.text[:300]
    return finished(client, run["id"])


def gone(client: TestClient, run: dict, note: str | None = None, choice: str = "go") -> dict:
    assert run["state"] == "at_gate", run
    assert answer(client, run["id"], choice, note).status_code == 200
    return finished(client, run["id"])


def test_it_holds_answers_gate_notes_and_steering_messages_in_the_order_of_time(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, asking("Which version?"), DONE, DONE)
    run = run_of(client, tmp_path, workflows)
    run = answered(client, run, "Version 2.")
    # A Steering message the Agent never got: its Attempt had ended.
    records.write_steering(attempt_directory(run), "late", "Keep the CLI.")

    ended = gone(client, run, "Mind the API.")

    assert ended["state"] == "completed", ended
    assert block(prompts(claude)[-1]) == (
        "Steering (step plan): Keep the CLI.\n\n"
        "Asked (step plan): Which version?\nAnswered: Version 2.\n\n"
        "Note at Gate ok (go): Mind the API."
    )


def test_with_nothing_said_it_reads_nothing(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, DONE, DONE)

    ended = gone(client, run_of(client, tmp_path, workflows))

    assert ended["state"] == "completed", ended
    assert block(prompts(claude)[-1]) == "(nothing)"


def test_the_steps_own_rounds_and_steering_messages_are_left_out(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = f"""\
version: 1
projects: [mine]
steps:
  - id: plan
    type: agent
    changes_files: false
    {BLOCK}
{OUTPUT}{ASKS}"""
    returns(claude, asking("Which version?"), DONE)
    run = run_of(client, tmp_path, workflows, text)
    records.write_steering(attempt_directory(run), "late", "Keep the CLI.")

    ended = answered(client, run, "Version 2.")

    assert ended["state"] == "completed", ended
    last = prompts(claude)[-1]
    assert block(last) == "(nothing)"
    # Each once, as its own round and Steering message.
    assert last.count("Which version?") == 1
    assert last.count("Keep the CLI.") == 1


def test_the_same_steps_rounds_in_an_earlier_pass_of_a_repeat_are_in_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    text = f"""\
version: 2
projects: [mine]
steps:
  - id: polish
    type: repeat
    max: 2
    until: {{value: review.outcome, in: [done]}}
    steps:
      - id: review
        type: agent
        changes_files: false
        {BLOCK}
        output:
          type: object
          required: [outcome, comment]
          properties:
            outcome: {{type: string, enum: [done, more, needs_info]}}
            comment: {{type: string}}
        ask: {{when: {{outcome: [needs_info]}}, questions: comment}}
"""
    returns(claude, asking("Which version?"), {"outcome": "more", "comment": ""}, DONE)

    ended = answered(client, run_of(client, tmp_path, workflows, text), "Version 2.")

    assert ended["state"] == "completed", ended
    assert [block(p) for p in prompts(claude)] == [
        "(nothing)",
        "(nothing)",
        "Asked (step review): Which version?\nAnswered: Version 2.",
    ]


def test_what_was_said_in_an_earlier_run_is_not_in_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, DONE, DONE, DONE, DONE)
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "flow", FLOW)
    task = make_task(client, project["id"], "Fix it")
    first = finished(client, dispatched(client, task["id"], "flow")["id"])
    assert gone(client, first, "Mind the API.")["state"] == "completed"

    second = finished(client, dispatched(client, task["id"], "flow")["id"])

    assert gone(client, second)["state"] == "completed"
    assert block(prompts(claude)[-1]) == "(nothing)"


@pytest.mark.parametrize("own", [False, True])
def test_over_20000_characters_the_longest_questions_are_cut_and_never_your_text(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, own: bool
) -> None:
    question = "q" * 30_000
    said = ["a" * 9_000] * 3 if own else ["Version 2."]  # an Answer holds 10,000 at most
    returns(claude, *[asking(question) for _ in said], DONE, DONE)
    run = run_of(client, tmp_path, workflows)
    for text in said:
        run = answered(client, run, text)

    assert gone(client, run)["state"] == "completed"

    found = block(prompts(claude)[-1])
    entries = found.split("Asked (step plan): ")[1:]
    assert len(entries) == len(said)
    for entry, text in zip(entries, said, strict=True):
        kept, rest = entry.split("\n[… cut, ", 1)
        number, tail = rest.split(" more characters]", 1)
        assert kept == "q" * len(kept)
        assert len(kept) + int(number) == len(question)
        assert tail.strip() == f"Answered: {text}"
        assert (kept == "") is own
    if not own:
        assert len(found) == 20_000


def test_a_model_step_may_name_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, ollama: StandInOllama
) -> None:
    fields = {"name": "local", "address": ollama.address, "model": "gemma4:e4b"}
    assert client.post("/api/backends", json=fields).status_code == 201
    text = f"""\
version: 1
projects: [mine]
steps:
  - {{id: ok, type: gate, message: Go, answers: [go, "no"]}}
  - id: label
    type: model
    {BLOCK}
    backend: local
{OUTPUT}"""
    ollama.answer(DONE)

    ended = gone(client, run_of(client, tmp_path, workflows, text), "Mind the API.")

    assert ended["state"] == "completed", ended
    content = ollama.calls[-1]["messages"][0]["content"]
    assert block(content) == "Note at Gate ok (go): Mind the API."


@pytest.mark.parametrize(
    "step",
    [
        '{id: a, type: gate, message: "{{ your_words }}", answers: [go, stop]}',
        '{id: a, type: notify, message: "{{ your_words }}"}',
        '{id: a, type: task, note: "{{ your_words }}"}',
    ],
)
def test_only_the_prompt_of_an_agent_or_model_step_may_name_it(
    client: TestClient, workflows: Path, step: str
) -> None:
    text = f"version: 1\nprojects: [mine]\nsteps:\n  - {step}\n"

    problem = checked(client, workflows, text)

    assert problem is not None and "{{ your_words }}" in problem and "`prompt`" in problem


# --- between a Parent Run and its Child Runs --------------------------------------------------


@pytest.fixture
def committing(git: FakeGit, tmp_path: Path) -> None:
    git.make_repository(tmp_path)
    git.commits_on_add = True


@pytest.mark.usefixtures("committing")
def test_a_parent_run_has_what_each_child_run_was_told_and_a_child_run_the_gate_that_approved_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    head = """\
version: 1
projects: [mine]
steps:
  - {id: first, type: gate, message: Ready, answers: [go, "no"]}
"""
    after = f"""\
  - {{id: all, type: join, delegate: hand}}
  - {{id: review, type: agent, changes_files: false, {BLOCK}}}
"""
    parent = head + PARENT.split("steps:\n", 1)[1] + after
    child = CHILD.replace('Build "{{ task.title }}".', "BEGIN\n      {{ your_words }}\n      END")
    child = child[: child.index("    output:")] + OUTPUT + ASKS
    project = make_project(client, tmp_path, "mine")
    project = updated(client, project["id"], parallel_sessions=True)
    task = make_task(client, project["id"], "the big one")
    write_workflow(workflows, "child", child)
    write_workflow(workflows, "flow", parent)
    built = {"lines": [stand_in_claude.init(), stand_in_claude.result(DONE)]}
    asks = {"lines": [stand_in_claude.init(), stand_in_claude.result(asking("Which one?"))]}
    plan_then(claude, asks, built, built, built, plan=ITEMS[:1])
    run = finished(client, dispatched(client, task["id"], "flow")["id"], timeout=60)
    run = gone(client, run, "Only the parent hears this.")
    run = gone(client, run, "Keep the old names.")
    [one] = children_of(client, run)
    one = finished(client, one["id"], timeout=60)
    one = answered(client, one, "Skip criterion 3.")
    assert one["state"] == "completed", one

    ended = finished(client, run["id"], timeout=60)

    assert ended["state"] == "completed", ended
    [first, again, combined] = [block(p) for p in prompts(claude) if "BEGIN" in p]
    assert first == again.split("\n\n")[0] == "Note at Gate ok (go): Keep the old names."
    number = one["task_number"]
    assert combined == (
        "Note at Gate first (go): Only the parent hears this.\n\n"
        "Note at Gate ok (go): Keep the old names.\n\n"
        f"In Child Task T-{number} {ITEMS[0]['title']}:\n"
        "Asked (step build): Which one?\nAnswered: Skip criterion 3."
    )


def test_an_unchanged_file_is_told_nothing_of_it(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    returns(claude, DONE, DONE)

    ended = gone(
        client,
        run_of(client, tmp_path, workflows, FLOW.replace(BLOCK, "prompt: Build.")),
        "Mind the API.",
    )

    assert ended["state"] == "completed", ended
    assert prompts(claude)[-1] == "Build."
