"""`cdeck task guide`: the tracker document an Agent reads, and every command in it, run."""

import io
import re
import shlex
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import pytest
from cdeck_cli_runner import DEFAULT_ENV, CdeckCli
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from run_helpers import TRIAGE_LOCAL, dispatched, finished
from test_agent_step_runs import succeeds
from test_notes import AGENT
from test_projects import make_project
from test_tasks import make_task
from workflow_helpers import write_workflow

from cdeck.cli import main
from cdeck.cli.api import Reply
from cdeck.cli.app import build_parser
from cdeck.note_category import CATEGORIES

GUIDE = resources.files("cdeck.cli").joinpath("guide.md").read_text(encoding="utf-8")


@dataclass
class Example:
    argv: list[str]
    stdin: str
    group: str = "task"

    @property
    def verb(self) -> str:
        return self.argv[0]

    def __str__(self) -> str:
        return " ".join([self.group, *(shlex.quote(a) for a in self.argv)])


def examples() -> list[Example]:
    """The `cdeck task ...`, `run ...`, `workflow ...` and `project ...` commands in the guide's
    ```sh blocks, a heredoc as its stdin.
    """
    found: list[Example] = []
    for block in re.findall(r"```sh\n(.*?)```", GUIDE, re.DOTALL):
        lines = iter(block.splitlines())
        for line in lines:
            stdin = ""
            heredoc = re.search(r"<<'(\w+)'$", line)
            if heredoc:
                line = line[: heredoc.start()]
                body = []
                for text in lines:
                    if text == heredoc.group(1):
                        break
                    body.append(text)
                stdin = "\n".join(body) + "\n"
            words = shlex.split(line)
            assert words[0] == "cdeck" and words[1] in ("task", "run", "workflow", "project"), line
            found.append(Example(words[2:], stdin, words[1]))
    return found


EXAMPLES = examples()


class NoNetwork:
    def send(self, *args, **kwargs) -> Reply:
        raise AssertionError("the guide needed cdeck")


def test_the_guide_is_printed_without_a_running_cdeck_or_a_project() -> None:
    out = io.StringIO()

    code = main(
        ["task", "guide"],
        env={},
        cwd="/",
        stdout=out,
        stderr=io.StringIO(),
        transport=NoNetwork(),
    )

    assert code == 0
    assert out.getvalue().rstrip("\n") == GUIDE.rstrip("\n")


def test_the_guide_has_the_headings_a_skill_looks_for() -> None:
    headings = re.findall(r"^#+ (.*)$", GUIDE, re.MULTILINE)

    assert "Conventions" in headings
    assert 'When a skill says "publish to the issue tracker"' in headings
    assert 'When a skill says "fetch the relevant ticket"' in headings
    assert "Wayfinding operations" in headings
    for name in ("Create an issue", "Blocking", "Frontier query", "Claim", "Resolve", "Map"):
        assert f"**{name}**" in GUIDE


def test_the_guide_covers_what_a_ticket_goes_through() -> None:
    verbs = {example.verb for example in EXAMPLES}

    assert verbs >= {
        "create",
        "show",
        "list",
        "edit",
        "label",
        "note",
        "move",
        "finish",
        "parent",
        "block",
        "claim",
        "mark",
    }


def test_the_guide_covers_reading_a_run() -> None:
    assert "## Reading a Run" in GUIDE
    assert {e.verb for e in EXAMPLES if e.group == "run"} == {"list", "show", "log"}
    assert any("--output" in e.argv for e in EXAMPLES if e.group == "run")


def test_the_guide_says_which_category_a_note_gets() -> None:
    for category in (*CATEGORIES, "plain"):
        assert f"`{category}`" in GUIDE
    notes = [e.argv for e in EXAMPLES if e.group == "task" and e.verb == "note"]
    used = {argv[argv.index("--category") + 1] for argv in notes if "--category" in argv}
    assert used >= {"brief", "decision", "research", "report"}
    assert "Superseded" in GUIDE
    assert "never both" in GUIDE


def test_the_guide_says_what_an_agent_needs_to_be_told() -> None:
    assert "An Agent may not" in GUIDE
    assert "agent_forbidden" in GUIDE
    assert "`cdeck task finish`, never through a pull request" in GUIDE
    assert "## Keeping Tasks current" in GUIDE
    assert "as soon as its work is done" in GUIDE
    assert "not the subagents of one Session" in GUIDE
    assert "`T-42` is a Task. `#42` is the GitHub Issue" in GUIDE


def fresh_tasks(client: TestClient, project: dict, words: list[str]) -> list[str]:
    """The words with each `T-n` of the guide replaced by a new Task of its own, and each Note
    number by a new Note on the Task named, or on one made for it.
    """
    made: dict[str, str] = {}

    def swap(match: re.Match[str]) -> str:
        name = match.group(0)
        if name not in made:
            made[name] = f"T-{make_task(client, project['id'], f'for {name}')['id']}"
        return made[name]

    swapped = [re.sub(r"T-\d+", swap, word) for word in words]
    for at, word in enumerate(swapped):
        names_a_note = ("--note", "mark", "--superseded-by", "--supersedes")
        if not (word.isdigit() and swapped[at - 1] in names_a_note):
            continue
        # A fresh database: a Task's id is its number.
        named = next((w for w in swapped if w.startswith("T-")), None)
        task = int(named[2:]) if named else make_task(client, project["id"], "noted")["id"]
        note = client.post(f"/api/tasks/{task}/notes", json={"text": "n"}, headers=AGENT)
        swapped[at] = str(note.json()["id"])
    return swapped


@pytest.mark.parametrize("example", [e for e in EXAMPLES if e.group == "run"], ids=str)
def test_every_run_command_in_the_guide_runs_against_a_task_with_a_run(
    example: Example,
    cdeck_cli: CdeckCli,
    client: TestClient,
    tmp_path: Path,
    workflows: Path,
    claude: Path,
) -> None:
    project = make_project(client, tmp_path, "mine")
    write_workflow(workflows, "triage", TRIAGE_LOCAL, projects="mine")
    task = make_task(client, project["id"], "Fix the thing")
    succeeds(claude)
    finished(client, dispatched(client, task["id"], "triage")["id"])
    argv = [re.sub(r"T-\d+", f"T-{task['id']}", word) for word in example.argv]

    result = cdeck_cli.run(*argv, cwd=project["working_dir"])

    assert (result.code, result.err) == (0, "")
    assert result.out


@pytest.mark.parametrize("example", [e for e in EXAMPLES if e.group == "task"], ids=str)
def test_every_command_in_the_guide_runs(
    example: Example,
    cdeck_cli: CdeckCli,
    client: TestClient,
    project: dict,
    session_host: FakeSessionHost,
) -> None:
    argv = fresh_tasks(client, project, example.argv)
    env = DEFAULT_ENV
    if example.verb == "claim":
        holder = make_task(client, project["id"], "the Session")["id"]
        session_host.open(holder)
        env = {**DEFAULT_ENV, "CDECK_SESSION_TASK": str(holder)}
        if "--release" in argv:
            assert cdeck_cli(*argv[:2], env=env, cwd=project["working_dir"]).code == 0

    result = cdeck_cli(*argv, stdin=example.stdin, env=env, cwd=project["working_dir"])

    said = ""
    if (example.group, example.verb) == ("task", "create") and "--parent" not in argv:
        said = f"{result.out.strip()} is in Intake until the person takes it on in cdeck.\n"
    assert (result.code, result.err) == (0, said)


WORKFLOW_EXAMPLES = [e for e in EXAMPLES if e.group == "workflow"]


def test_the_guide_names_the_workflow_commands_in_the_order_an_agent_uses_them() -> None:
    assert "## Building a Workflow" in GUIDE
    assert [e.verb for e in WORKFLOW_EXAMPLES] == [
        "list",
        "show",
        "kinds",
        "kind",
        "patterns",
        "templates",
        "validate",
        "draft",
    ]


@pytest.mark.parametrize("example", EXAMPLES, ids=str)
def test_every_command_in_the_guide_matches_the_commands_parser(example: Example) -> None:
    """Parsed by the command's own parser, so a renamed command or option fails here."""
    try:
        args = build_parser().parse_args([example.group, *example.argv])
    except SystemExit as exit:
        raise AssertionError(f"the parser refuses: cdeck {example}") from exit

    assert (args.group, args.command) == (example.group, example.verb)


@pytest.mark.parametrize(
    "example",
    [e for e in WORKFLOW_EXAMPLES if e.verb in ("list", "kinds", "kind", "patterns", "templates")],
    ids=str,
)
def test_the_workflow_commands_that_read_cdeck_run_as_in_the_guide(
    example: Example, cdeck_cli: CdeckCli, project: dict
) -> None:
    result = cdeck_cli.group("workflow", *example.argv, cwd=project["working_dir"])

    assert (result.code, result.err) == (0, "")
    assert result.out


def test_every_project_command_in_the_guide_runs_as_the_guide_says(
    cdeck_cli: CdeckCli, client: TestClient, project: dict
) -> None:
    examples = [e for e in EXAMPLES if e.group == "project"]
    assert "## Proposing Kinds, Areas and Tracks" in GUIDE
    assert [e.verb for e in examples] == ["show", "draft"]
    task = make_task(client, project["id"], "the Session")["id"]
    env = {**DEFAULT_ENV, "CDECK_SESSION_TASK": str(task)}
    cwd = project["working_dir"]
    lists = cdeck_cli.group("project", "show", "--json", env=env, cwd=cwd).out
    for example in examples:
        for word in example.argv:
            if word.endswith(".json"):
                (Path(cwd) / word).write_text(lists)

        result = cdeck_cli.group("project", *example.argv, env=env, cwd=cwd)

        assert (result.code, result.err) == (0, "")
        assert result.out
