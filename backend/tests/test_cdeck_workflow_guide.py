"""`cdeck workflow guide`: the document an Agent in any Project updates Workflow copies by
(ADR-0079), held to the files, the schema and the commands cdeck ships.

The Run of an old file is in a Project laid out unlike this repository: a Makefile, no GitHub and
no tests of its own.
"""

# ruff: noqa: F811  (`gearbox` is a fixture)

import io
import re
import shlex
from pathlib import Path

import pytest
import stand_in_claude
import yaml
from cdeck_cli_runner import CdeckCli
from fastapi.testclient import TestClient
from reference_helpers import SKILLS, WORKFLOWS
from run_helpers import dispatched, finished
from test_cdeck_task_guide import NoNetwork
from test_review_loop import (
    gearbox,  # noqa: F401  (a fixture)
    steps_of,
)
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.cli import main
from cdeck.cli.app import build_parser
from cdeck.cli.workflow_commands.guide import SKILLS as GUIDE_SKILLS
from cdeck.workflows import files, starting_points

BLOCK = starting_points.TEMPLATES.parent / "codex-review.md"
SKILL_FILES = starting_points.TEMPLATES.parent / "skills"
# The files the guide's two tables are about.
LOOPS = ("small", "trivial", "breakdown")
TABLED = (*LOOPS, "implement")


def printed() -> str:
    out = io.StringIO()
    code = main(
        ["workflow", "guide"],
        env={},
        cwd="/",
        stdout=out,
        stderr=io.StringIO(),
        transport=NoNetwork(),
    )
    assert code == 0
    return out.getvalue()


GUIDE = printed()
# The guide's own words, without the block and the skills it prints from their places.
OWN = GUIDE[: GUIDE.index(BLOCK.read_text())]


def shipped(name: str) -> dict:
    return yaml.safe_load((starting_points.TEMPLATES / f"{name}.yaml").read_text())


def shipped_steps(name: str) -> dict[str, dict]:
    return {s["id"]: s for s in files.walk(shipped(name)["steps"])}


def outputs(step: dict) -> set[str]:
    return set(step.get("output", {}).get("properties", {}))


def table(first_heading: str) -> list[list[str]]:
    """The rows of the table of the guide whose second column is headed `first_heading`."""
    lines = OWN.splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith(f"| File | {first_heading} |"))
    rows = []
    for line in lines[at + 2 :]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def named(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def test_it_holds_the_codex_block_and_ends_with_the_shipped_skills() -> None:
    assert BLOCK.read_text() in GUIDE
    at = 0
    for name in GUIDE_SKILLS:
        text = (SKILL_FILES / name / "SKILL.md").read_text()
        at = GUIDE.index(text, at)
    assert GUIDE.rstrip().endswith(text.rstrip() + "\n````")
    assert (SKILL_FILES / "LICENSE").read_text() in GUIDE


def test_the_skills_are_those_breakdown_names_and_the_copies_in_docs_are_theirs() -> None:
    named_skills = [s["skill"] for s in shipped_steps("breakdown").values() if "skill" in s]
    assert set(GUIDE_SKILLS) == {s for s in named_skills if s.startswith("breakdown-")}
    docs = WORKFLOWS / "skills"
    copies = {p.relative_to(docs) for p in docs.rglob("*") if p.is_file()}
    assert copies == {p.relative_to(SKILL_FILES) for p in SKILL_FILES.rglob("*") if p.is_file()}
    for path in copies:
        assert (docs / path).read_text() == (SKILL_FILES / path).read_text()


@pytest.mark.parametrize(
    "of_this_repository",
    ["docs/", "ADR-", "backend", "frontend", "uv run", "npm ", "pytest", "razorblade", "scripts/"],
)
def test_it_sends_nobody_to_the_repository_of_cdeck(of_this_repository: str) -> None:
    # The skills name the `docs/` and ADRs of whatever repository they are used in.
    assert of_this_repository not in OWN + BLOCK.read_text()
    assert "docs/workflows" not in GUIDE


def test_the_table_of_keys_is_what_the_shipped_files_hold() -> None:
    rows = table("`thinking: high`")

    assert [named(row[0])[0] for row in rows] == list(TABLED)
    for row in rows:
        name = named(row[0])[0]
        steps = shipped_steps(name)
        merge = next((s for s in steps.values() if s["type"] == "merge"), {})
        holding = lambda key, value: {i for i, s in steps.items() if s.get(key) == value}  # noqa: B023, E731
        assert set(named(row[1])) == holding("thinking", "high"), name
        assert set(named(row[2])) == holding("thinking", "medium"), name
        assert set(named(row[3])) == holding("keep_model", True), name
        assert named(row[4]) == merge.get("reviewed", []), name
        assert named(row[5]) == ([merge["tested"]] if "tested" in merge else []), name


def test_the_table_of_the_loop_names_the_steps_of_the_shipped_files() -> None:
    rows = table("The loop and what follows it")

    assert [named(row[0])[0] for row in rows] == list(LOOPS)
    for row in rows:
        name = named(row[0])[0]
        steps = list(shipped_steps(name))
        assert named(row[1]) == steps[steps.index("polish") :], name
        assert set(named(row[2])) <= set(steps[: steps.index("polish")]), name


def test_the_table_of_notes_is_what_the_shipped_files_hold() -> None:
    rows = table("Steps with that `notes`")

    assert [named(row[0])[0] for row in rows] == list(TABLED)
    for row in rows:
        name = named(row[0])[0]
        assert named(row[1]) == [i for i, s in shipped_steps(name).items() if "notes" in s], name


def vocabulary() -> set[str]:
    """Every word of the Workflow schema and of the shipped files: keys, step ids, output fields,
    values and Grants."""
    words: set[str] = set(starting_points.IDS)

    def take(value: object) -> None:
        if isinstance(value, dict):
            for key, inside in value.items():
                words.add(str(key))
                take(inside)
        elif isinstance(value, list):
            for inside in value:
                take(inside)
        elif isinstance(value, bool):
            words.add(str(value).lower())
        elif isinstance(value, int) or (isinstance(value, str) and re.fullmatch(r"[\w-]+", value)):
            words.add(str(value))

    take(files.schema())
    # The keys of `assess:`, as the guide names them under it.
    words.add("assess:")
    for name in starting_points.IDS:
        take(shipped(name))
        # A Grant a file holds as a comment, for you to fill in.
        text = (starting_points.TEMPLATES / f"{name}.yaml").read_text()
        words.update(re.findall(r"^  # (\w+):$", text, re.M))
    return words


# What the guide puts in backticks that is no name of the schema or of a shipped file.
OTHER = {
    "--workflow",
    # The headings of the text a change is judged against.
    "Goal",
    "Out of scope",
    "CLAUDE.md",
    "AGENTS.md",
    "small.yaml",
    "workflows-before-<date>/",
    "(Your Project's own rules go here.)",
    "$XDG_CONFIG_HOME/cdeck/workflows/",
    "~/.config/cdeck/workflows/",
    "~/.config/cdeck/workflows-before-2027-03-01/",
    "~/.claude/skills/",
    ".claude/skills/",
    "list",
    "show",
    "templates",
}


def test_every_key_and_step_it_names_exists() -> None:
    words = vocabulary()
    fields = {
        f"{step_id}.{field}"
        for name in starting_points.IDS
        for step_id, step in shipped_steps(name).items()
        for field in outputs(step)
    }
    texts = "".join(
        (starting_points.TEMPLATES / f"{n}.yaml").read_text() for n in (*TABLED, "triage")
    )
    prose = re.sub(r"^```.*?^```$", "", OWN, flags=re.M | re.S)
    unknown = []
    for span in re.findall(r"`([^`\n]+)`", prose):
        if span in OTHER or span in words or span in fields or span.startswith("cdeck "):
            continue
        if re.fullmatch(r"\{\{ [\w.-]+ \}\}", span):
            if span in texts:
                continue
        # `key: value`, as written in a file
        elif (
            (pair := re.fullmatch(r"(\w+):(?: (\w+))?", span))
            and set(filter(None, pair.groups())) <= words
            or span == "{ value: audit.result, in: [ok] }"
        ):
            continue
        unknown.append(span)

    assert unknown == [], ", ".join(unknown)


def test_it_names_each_step_that_takes_verify_commands() -> None:
    line = next(s for s in OWN.splitlines() if s.startswith("- **Verify commands**"))
    ids = r"((?:`[\w-]+`(?:, | and )?)+)"
    named_steps = {
        name: set(named(steps))
        for steps, names in re.findall(f"{ids} in {ids}", line)
        for name in named(names)
    }

    # A shipped file holds each step's block as a comment, for you to fill in.
    holding = {
        name: {
            re.findall(r"^ *- id: ([\w-]+)$", text[: block.start()], re.M)[-1]
            for block in re.finditer(r"^ *# verify:$", text, re.M)
        }
        for name in TABLED
        for text in [(starting_points.TEMPLATES / f"{name}.yaml").read_text()]
    }
    assert named_steps == holding


def test_its_example_of_the_merge_step_is_the_shipped_one() -> None:
    fence = re.search(r"^```yaml\n(.*?)^```$", OWN, re.M | re.S)
    assert fence
    [example] = yaml.safe_load(fence.group(1))
    merge = next(s for s in shipped("small")["steps"] if s["type"] == "merge")

    assert example.items() <= merge.items()


def commands() -> list[list[str]]:
    found = []
    for block in re.findall(r"^```sh\n(.*?)^```$", OWN, re.M | re.S):
        lines = iter(block.splitlines())
        for line in lines:
            if heredoc := re.search(r"<<'(\w+)'$", line):
                line = line[: heredoc.start()]
                for text in lines:
                    if text == heredoc.group(1):
                        break
            found.append(shlex.split(line))
    return found + [shlex.split(span) for span in re.findall(r"`(cdeck [^`]+)`", OWN)]


def test_every_command_it_names_is_one_of_cdeck() -> None:
    found = commands()
    assert len(found) > 8
    for words in found:
        assert words[0] == "cdeck", words
        build_parser().parse_args([w if w != "ID" else "small" for w in words[1:]])


def test_an_agent_gets_the_shipped_files_and_sees_whether_cdeck_is_new_enough(
    cdeck_cli: CdeckCli, client: TestClient
) -> None:
    for name in starting_points.IDS:
        assert f"`{name}`" in GUIDE
        got = cdeck_cli.group("workflow", "templates", name)
        assert got.out.rstrip() == (starting_points.TEMPLATES / f"{name}.yaml").read_text().rstrip()
    for kind, keys in (
        ("agent", ["thinking", "keep_model", "fallback"]),
        ("merge", ["reviewed", "tested"]),
        ("agent", ["notes"]),
        ("task", ["category", "supersedes"]),
    ):
        fields = cdeck_cli.group("workflow", "kind", kind, "--json").json()["fields"]
        assert set(keys) <= {f["name"] for f in fields}


# A copy as made before the ladder: a review, its fix on a fork, a test step and a Merge step.
OLD = """\
version: 1
name: old
projects: [gearbox]
steps:
  - id: build
    type: agent
    prompt: Build what the Task asks.
  - id: check
    type: agent
    changes_files: false
    prompt: Read the branch and say whether it is good.
    output:
      type: object
      required: [verdict]
      properties: { verdict: { type: string, enum: [clean, fix] } }
  - id: verdict
    type: condition
    value: check.verdict
    cases:
      fix:
        - { id: repair, type: agent, prompt: Repair what the review found. }
    otherwise: []
  - id: prove
    type: agent
    prompt: Run make check.
    output:
      type: object
      required: [result]
      properties: { result: { type: string, enum: [green, red] } }
  - id: merge
    type: merge
"""


def test_an_old_file_runs_as_before_and_only_the_verdict_is_new(
    cdeck_cli: CdeckCli,
    client: TestClient,
    claude: Path,
    workflows: Path,
    gearbox: dict,
) -> None:
    write_workflow(workflows, "old", OLD)
    before = {p: p.read_bytes() for p in workflows.iterdir()}

    assert cdeck_cli.group("workflow", "guide").code == 0

    assert {p: p.read_bytes() for p in workflows.iterdir()} == before
    assert client.get("/api/workflow-drafts").json() == []

    results = [{}, {"verdict": "fix"}, {}, {"result": "red"}]
    stand_in_claude.script(
        claude,
        sequence=[
            {"lines": [stand_in_claude.init(skills=SKILLS), stand_in_claude.result(r)]}
            for r in results
        ],
    )
    run = finished(
        client, dispatched(client, make_task(client, gearbox["id"], "Shift")["id"], "old")["id"]
    )

    assert run["state"] == "completed", run
    states = {s["key"]: s["state"] for s in run["steps"]}
    assert [states[k] for k in ("build", "check", "repair", "prove")] == ["succeeded"] * 4
    asked = [call["stdin"] for call in stand_in_claude.calls(claude)]
    written = steps_of(workflows / "old.yaml")
    for prompt, step in zip(asked, ("build", "check", "repair", "prove"), strict=True):
        assert written[step]["prompt"] in prompt
    verdict = run["merge_verdict"]
    assert (verdict["ready"], verdict["reviews"], verdict["test"]) == (True, None, None)


def test_it_says_how_a_triage_file_is_brought_up_to_date() -> None:
    part = OWN[OWN.index("### The Triage file") : OWN.index("## 4. Check")]
    step = shipped_steps("triage")["triage"]

    assert "{{ tasks_folder }}" in part and "{{ tasks_folder }}" in step["prompt"]
    assert "{{ blocked_by }}" in part and "{{ blocked_by }}" in step["prompt"]
    assert "(Your Project's own rules go here.)" in step["prompt"]
    assert f"`model: {step['model']}`" in part and f"`thinking: {step['thinking']}`" in part
    minutes, usd = step["limits"]["minutes"], step["limits"]["usd"]
    assert f"{minutes} minutes and {usd} USD" in part
    assert {"note", "suggest"} <= set(step["assess"])
    assert "`note: note`" in part and "`suggest:`" in part
    assert "cdeck workflow templates triage" in part and "Draft" in part
