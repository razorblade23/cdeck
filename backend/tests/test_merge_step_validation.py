"""Where a Merge step may be in a Workflow file (ADR-0042): nothing but a Condition or a Notify step
after it on any path, one Merge step on a path, and something to merge before it on every path.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_combine_steps import COMBINE, LINK
from test_creating_task_validation import CREATE, GATE, PLAN
from test_creating_task_validation import HEAD as COMBINE_HEAD
from test_delegate_validation import DELEGATE, entry_of
from test_workflow_error_location import at, validate

HEAD = (
    "version: 1\nprojects: [web]\nsteps:\n"
    + "  - {id: ask, type: gate, message: Go on, answers: [go]}\n"
)
BUILD = "  - {id: build, type: agent, prompt: Build.}\n"
LOOK = "  - {id: look, type: agent, changes_files: false, prompt: Look.}\n"
MERGE = "  - {id: merge, type: merge}\n"
SAY = "  - {id: say, type: notify, message: Done.}\n"
ASK = "  - {id: again, type: gate, message: Again, answers: [go]}\n"
SPLIT = (
    "  - id: split\n    type: condition\n    value: ask.answer\n    cases:\n      go: [{c}]\n"
    "    otherwise: []\n"
)
pytestmark = pytest.mark.usefixtures("web_project")


def problem_of(client: TestClient, workflows: Path, text: str) -> dict:
    return validate(client, workflows, text)


def test_a_merge_step_after_an_agent_step_that_changes_files_is_valid(
    client: TestClient, workflows: Path
) -> None:
    assert problem_of(client, workflows, HEAD + BUILD + MERGE)["error"] is None


def test_only_a_notify_step_and_a_condition_may_come_after_it(
    client: TestClient, workflows: Path
) -> None:
    tail = (
        "  - id: after\n    type: condition\n    value: ask.answer\n    cases:\n"
        "      go: [{id: say, type: notify, message: Merged.}]\n    otherwise: []\n"
    )
    for text in (HEAD + BUILD + MERGE + SAY, HEAD + BUILD + MERGE + tail):
        assert problem_of(client, workflows, text)["error"] is None


def test_a_merge_step_may_be_on_a_branch_of_a_condition_after_a_step_that_changes_files(
    client: TestClient, workflows: Path
) -> None:
    text = HEAD + BUILD + SPLIT.format(c="{id: merge, type: merge}")

    assert problem_of(client, workflows, text)["error"] is None


def test_a_combine_step_is_something_to_merge(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = COMBINE_HEAD + PLAN + GATE + CREATE + DELEGATE + LINK + COMBINE + MERGE

    entry = entry_of(client, tmp_path, workflows, text)

    assert "merge" not in (entry["unusable_reason"] or "").lower()


BOTH = (
    "  - id: split\n    type: condition\n    value: ask.answer\n    cases:\n      go: [{a}]\n"
    "    otherwise: [{b}]\n"
)


def test_a_merge_step_after_a_condition_whose_every_branch_changes_files_is_valid(
    client: TestClient, workflows: Path
) -> None:
    both = BOTH.format(
        a="{id: one, type: agent, prompt: One.}", b="{id: two, type: agent, prompt: Two.}"
    )

    assert problem_of(client, workflows, HEAD + LOOK + both + MERGE)["error"] is None


def test_a_merge_step_after_a_condition_with_a_branch_that_gives_nothing_is_refused(
    client: TestClient, workflows: Path
) -> None:
    one_short = BOTH.format(
        a="{id: one, type: agent, prompt: One.}",
        b="{id: look2, type: agent, changes_files: false, prompt: Look.}",
    )

    found = problem_of(client, workflows, HEAD + LOOK + one_short + MERGE)

    assert found["error"] and "Merge" in found["error"]
    assert found["location"] == at([3], "type")


@pytest.mark.parametrize(
    ("text", "location"),
    [
        # Nothing before it that changes files.
        (HEAD + MERGE, at([1], "type")),
        (HEAD + LOOK + MERGE, at([2], "type")),
        (HEAD + SAY + MERGE, at([2], "type")),
        # Not on every path: the step that changes files is in a branch only.
        (
            HEAD + LOOK + SPLIT.format(c="{id: build, type: agent, prompt: B.}") + MERGE,
            at([3], "type"),
        ),
        # Another kind of step after it, on any path.
        (HEAD + BUILD + MERGE + BUILD.replace("build", "more"), at([3], "type")),
        (HEAD + BUILD + MERGE + ASK, at([3], "type")),
        (HEAD + BUILD + MERGE + "  - {id: again, type: merge}\n", at([3], "type")),
        # Even inside a branch of a Condition after it.
        (
            HEAD
            + BUILD
            + MERGE
            + "  - id: after\n    type: condition\n    value: ask.answer\n    cases:\n"
            "      go: [{id: more, type: agent, prompt: More.}]\n    otherwise: []\n",
            at([3, 0, 0], "type"),
        ),
        # A Merge step on a branch is followed, on that path, by what comes after the Condition.
        (HEAD + BUILD + SPLIT.format(c="{id: merge, type: merge}") + ASK, at([3], "type")),
    ],
)
def test_a_merge_step_in_a_wrong_place_is_refused_where_it_is_wrong(
    client: TestClient, workflows: Path, text: str, location: dict
) -> None:
    found = problem_of(client, workflows, text)

    assert found["error"]
    assert "Merge" in found["error"]
    assert found["location"] == location


def test_a_merge_step_takes_no_field_of_its_own(client: TestClient, workflows: Path) -> None:
    text = HEAD + BUILD + "  - {id: merge, type: merge, method: squash}\n"

    found = problem_of(client, workflows, text)

    assert found["error"]
    assert found["location"] == at([2])


def test_the_workflow_schema_knows_the_merge_step(client: TestClient) -> None:
    schema = client.get("/api/workflow-schema").json()

    assert "merge" in schema["$defs"]["step"]["properties"]["type"]["enum"]
    assert schema["$defs"]["merge"]["additionalProperties"] is False
    assert "required" not in schema["$defs"]["merge"]


def with_fix_checks(block: str) -> str:
    return HEAD + BUILD + f"  - {{id: merge, type: merge, fix_checks: {block}}}\n"


@pytest.mark.parametrize(
    "block",
    ["{}", "{rounds: 3, agent: codex, model: gpt, limits: {tokens: 1000}}", "{rounds: 1}"],
)
def test_a_merge_step_may_opt_in_to_fixing_failed_checks(
    client: TestClient, workflows: Path, block: str
) -> None:
    assert problem_of(client, workflows, with_fix_checks(block))["error"] is None


@pytest.mark.parametrize(
    ("block", "complaint"),
    [
        ("{rounds: 0}", "0"),
        ("{rounds: 4}", "4"),
        ("{prompt: Fix it.}", "'prompt' was unexpected"),
        ("{retries: 2}", "'retries' was unexpected"),
    ],
)
def test_fix_checks_takes_rounds_of_one_to_three_and_no_prompt(
    client: TestClient, workflows: Path, block: str, complaint: str
) -> None:
    found = problem_of(client, workflows, with_fix_checks(block))

    assert complaint in found["error"]


def test_the_workflow_schema_has_the_same_rules_for_fix_checks(client: TestClient) -> None:
    merge = client.get("/api/workflow-schema").json()["$defs"]["merge"]
    block = merge["properties"]["fix_checks"]

    assert block["additionalProperties"] is False
    assert "prompt" not in block["properties"]
    assert (block["properties"]["rounds"]["minimum"], block["properties"]["rounds"]["maximum"]) == (
        1,
        3,
    )


def with_resolve(block: str, more: str = "") -> str:
    return HEAD + BUILD + f"  - {{id: merge, type: merge, resolve: {block}{more}}}\n"


@pytest.mark.parametrize(
    "block",
    [
        "{}",
        "{rounds: 3, agent: codex, model: gpt, limits: {tokens: 1000}}",
        "{rounds: 1, verify: {commands: [{run: make check, dir: api}], rounds: 3, minutes: 5}}",
        "{agent: codex, verify: {commands: [{run: make}], model: gpt}}",
    ],
)
def test_a_merge_step_may_opt_in_to_resolving_conflicts(
    client: TestClient, workflows: Path, block: str
) -> None:
    assert problem_of(client, workflows, with_resolve(block))["error"] is None


def test_a_merge_step_may_both_resolve_conflicts_and_fix_failed_checks(
    client: TestClient, workflows: Path
) -> None:
    text = with_resolve("{}", ", fix_checks: {}")

    assert problem_of(client, workflows, text)["error"] is None


@pytest.mark.parametrize(
    ("block", "complaint", "field"),
    [
        ("{rounds: 0}", "0", ("resolve", "rounds")),
        ("{rounds: 4}", "4", ("resolve", "rounds")),
        ("{prompt: Resolve it.}", "'prompt' was unexpected", ("resolve",)),
        ("{retries: 2}", "'retries' was unexpected", ("resolve",)),
        ("", "Write `resolve: {}`", ("resolve",)),
        ("{verify: }", "which names no commands", ("resolve", "verify")),
        ("{verify: {}}", "'commands' is a required", ("resolve", "verify", "commands")),
        ("{grants: [net]}", "doesn't define", ("resolve", "grants", 0)),
        ("{limits: {tokens: 5}}", "takes no `tokens` limit", ("resolve", "limits", "tokens")),
        (
            "{agent: codex, limits: {usd: 5}}",
            "takes no `usd` limit",
            ("resolve", "limits", "usd"),
        ),
        (
            "{verify: {commands: [{run: make, dir: ../x}]}}",
            "doesn't leave it",
            ("resolve", "verify", "commands", 0, "dir"),
        ),
        (
            "{agent: codex, verify: {commands: [{run: make}], model: opus}}",
            "Codex offers no model 'opus'",
            ("resolve", "verify", "model"),
        ),
    ],
)
def test_a_mistake_in_resolve_makes_the_file_invalid_at_the_merge_step(
    client: TestClient, workflows: Path, block: str, complaint: str, field: tuple
) -> None:
    found = problem_of(client, workflows, with_resolve(block))

    assert complaint in found["error"]
    assert found["location"] == at([2], *field)


def test_each_block_of_a_merge_step_is_checked_by_its_own_agent(
    client: TestClient, workflows: Path
) -> None:
    text = with_resolve("{agent: codex, limits: {tokens: 5}}", ", fix_checks: {limits: {usd: 1}}")
    assert problem_of(client, workflows, text)["error"] is None

    text = with_resolve("{}", ", fix_checks: {limits: {tokens: 5}}")
    found = problem_of(client, workflows, text)

    assert found["location"] == at([2], "fix_checks", "limits", "tokens")


def test_the_workflow_schema_has_the_same_rules_for_resolve(client: TestClient) -> None:
    schema = client.get("/api/workflow-schema").json()
    block = schema["$defs"]["merge"]["properties"]["resolve"]

    assert block["additionalProperties"] is False
    assert "prompt" not in block["properties"]
    assert block["properties"]["verify"] == {"$ref": "#/$defs/verify"}
    rounds = block["properties"]["rounds"]
    assert (rounds["minimum"], rounds["maximum"], rounds["default"]) == (1, 3, 2)


@pytest.mark.parametrize(
    ("more", "sentence"),
    [
        ("", "Merges the Task's branch through its Pull request."),
        (
            ", resolve: {}",
            "Merges the Task's branch through its Pull request, and an Agent may resolve a "
            "Conflict with the default branch first.",
        ),
    ],
)
def test_the_sentence_of_a_merge_step_says_where_an_agent_may_resolve_its_conflict(
    client: TestClient, workflows: Path, more: str, sentence: str
) -> None:
    text = HEAD + BUILD + f"  - {{id: merge, type: merge{more}}}\n"

    assert problem_of(client, workflows, text)["sentences"]["merge"] == sentence
