"""What makes a Workflow file valid, as its listing tells."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from test_projects import make_project
from test_tasks import make_task
from test_workflow_error_location import validate
from workflow_helpers import listed, write_workflow

from cdeck.workflows import files

HEAD = "version: 1\nprojects: [mine]\n"
GATE = "  - {id: ask, type: gate, message: Go, answers: [go, no]}\n"
AGENT_WITH_OUTCOME = """\
  - id: triage
    type: agent
    changes_files: false
    output:
      type: object
      required: [outcome]
      properties:
        outcome: {type: string, enum: [a, b]}
        free: {type: string}
"""


def only_entry(client: TestClient, tmp_path: Path, workflows: Path, text: str) -> dict:
    project = make_project(client, tmp_path, "mine")
    task = make_task(client, project["id"])
    write_workflow(workflows, "flow", text)
    [entry] = listed(client, task["id"])
    return entry


def test_the_reference_pipeline_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (Path(__file__).parent / "triage_and_implement.yaml").read_text()

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["name"] == "triage and implement"
    # It is refused for the Task only for what the Task lacks, not for what the file says.
    assert "Local" in entry["unusable_reason"]
    assert "Parallel Sessions" in entry["unusable_reason"]


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        ("projects: [mine]\nsteps:\n" + GATE, "version"),
        ("version: 3\nprojects: [mine]\nsteps:\n" + GATE, "version"),
        ("version: 1\nsteps:\n" + GATE, "projects"),
        ("version: 1\nprojects: []\nsteps:\n" + GATE, "projects"),
        ("version: 1\nprojects: all\nsteps:\n" + GATE, "projects"),
        (HEAD + "steps:\n" + GATE + "extra: 1\n", "extra"),
        (HEAD, "steps"),
        (HEAD + "steps: []\n", "steps"),
        (HEAD + "steps:\n  - {id: a, type: shout}\n", "shout"),
        (HEAD + "steps:\n  - {type: gate, message: Go, answers: [go]}\n", "id"),
        (HEAD + "steps:\n  - {id: a, type: gate, message: Go, answers: [go], oops: 1}\n", "oops"),
        (HEAD + "steps:\n  - {id: a, type: gate, message: Go}\n", "answers"),
        (HEAD + "steps:\n  - {id: a, type: gate, message: Go, answers: []}\n", "answers"),
        (HEAD + "steps:\n  - {id: a, type: gate, answers: [go]}\n", "message"),
        (HEAD + "steps:\n  - {id: a, type: notify}\n", "message"),
        (HEAD + "steps:\n  - {id: a, type: issue}\n", "comment"),
        (HEAD + "steps:\n  - {id: a, type: agent, bash: ls}\n", "bash"),
        (HEAD + "steps:\n  - {id: a, type: agent, mcp: {}}\n", "mcp"),
        (HEAD + "grants:\n  g: {sandbox: false}\nsteps:\n" + GATE, "sandbox"),
        (HEAD + "grants:\n  g: {mcp_servers: {x: {}}}\nsteps:\n" + GATE, "mcp_servers"),
        (HEAD + "grants:\n  g: {env: {TOKEN: x}}\nsteps:\n" + GATE, "env"),
        (HEAD + "grants:\n  g: {token: abc}\nsteps:\n" + GATE, "token"),
        (HEAD + "grants:\n  g: {usd: 100}\nsteps:\n" + GATE, "usd"),
        (HEAD + "grants:\n  g: {minutes: 999}\nsteps:\n" + GATE, "minutes"),
        (HEAD + "grants:\n  g: {unsandboxed: true}\nsteps:\n" + GATE, "unsandboxed"),
        (HEAD + "grants:\n  g: {domains: pypi.org}\nsteps:\n" + GATE, "domains"),
        (HEAD + "grants:\n  g: {command_minutes: 0}\nsteps:\n" + GATE, "command_minutes"),
        (HEAD + "steps:\n  - {id: a, type: agent, limits: {minutes: 0}}\n", "minutes"),
        (HEAD + "steps:\n  - {id: a, type: condition, value: x.y, cases: {k: []}}\n", "otherwise"),
    ],
)
def test_a_file_the_schema_forbids_is_unusable_with_the_place_it_is_wrong(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def notify(message: str) -> str:
    return f"  - {{id: n, type: notify, message: '{message}'}}\n"


def condition(value: str) -> str:
    return f"  - {{id: c, type: condition, value: {value}, cases: {{a: []}}, otherwise: []}}\n"


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (HEAD + "steps:\n" + GATE + GATE, "more than once"),
        (HEAD + "steps:\n  - {id: a, type: agent, grants: [nope]}\n", "nope"),
        (HEAD + "steps:\n" + notify("{{ later.x }}"), "later.x"),
        (HEAD + "steps:\n" + notify("{{ issue | upper }}"), "upper"),
        (HEAD + "steps:\n  - {id: a, type: task, add: ['{{ task.title }}']}\n", "literal"),
        (HEAD + "steps:\n" + AGENT_WITH_OUTCOME + notify("{{ triage.nope }}"), "triage.nope"),
        (HEAD + "steps:\n" + notify("{{ n.x }}"), "n.x"),
        (HEAD + "steps:\n" + AGENT_WITH_OUTCOME + condition("triage.free"), "required `enum`"),
        (HEAD + "steps:\n" + AGENT_WITH_OUTCOME + condition("nobody.outcome"), "nobody.outcome"),
    ],
)
def test_a_file_whose_names_do_not_resolve_is_unusable_with_the_reason(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_a_value_made_in_a_branch_cannot_be_named_after_the_condition(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + "steps:\n"
        + AGENT_WITH_OUTCOME
        + "  - id: c\n    type: condition\n    value: triage.outcome\n    cases:\n"
        + "      a:\n        - {id: ask, type: gate, message: Go, answers: [go]}\n"
        + "    otherwise: []\n"
        + notify("{{ ask.answer }}")
    )

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert "ask.answer" in entry["unusable_reason"]


def test_a_gates_answer_and_a_required_enum_can_be_named_inside_a_branch(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + "steps:\n"
        + AGENT_WITH_OUTCOME
        + GATE
        + "  - id: c\n    type: condition\n    value: triage.outcome\n    cases:\n"
        + "      a:\n        - {id: n, type: notify, message: '{{ ask.answer }} {{ ask.note }}'}\n"
        + "    otherwise: []\n"
        + "  - {id: d, type: condition, value: ask.answer, cases: {go: []}, otherwise: []}\n"
        + notify("{{ task.title }} {{ triage.outcome }}").replace("id: n", "id: m")
    )

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["unusable_reason"] is None


def test_yes_and_no_are_text_and_not_booleans(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = HEAD + "steps:\n  - {id: a, type: gate, message: Go, answers: [yes, no]}\n"

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["unusable_reason"] is None


def test_a_step_may_name_several_grants(
    client: TestClient, tmp_path: Path, workflows: Path
) -> None:
    text = (
        HEAD
        + "grants:\n  a: {domains: [pypi.org]}\n  b: {web_tools: true}\n"
        + "steps:\n  - {id: s, type: agent, changes_files: false, grants: [a, b]}\n"
    )

    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is True


def asking(ask: str, required: str = "[outcome, more, text, count]") -> str:
    """A file of one Agent step with this `ask`."""
    return (
        HEAD
        + "steps:\n  - id: triage\n    type: agent\n    changes_files: false\n"
        + f"    ask: {ask}\n"
        + "    output:\n      type: object\n"
        + f"      required: {required}\n"
        + "      properties:\n"
        + "        outcome: {type: string, enum: [ready, needs_info]}\n"
        + "        more: {type: boolean, enum: [true, false]}\n"
        + "        text: {type: string}\n"
        + "        count: {type: integer}\n"
    )


WHEN = "when: {outcome: [needs_info]}"


@pytest.mark.parametrize(
    "ask",
    [
        "{" + WHEN + ", questions: text}",
        "{when: {outcome: [needs_info, ready], more: ['true']}, questions: text}",
    ],
)
def test_an_ask_of_required_enums_and_a_required_text_field_is_valid(
    client: TestClient, tmp_path: Path, workflows: Path, ask: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, asking(ask))

    assert entry["unusable_reason"] is None


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (asking("{questions: text}"), "'when' is a required property"),
        (asking("{" + WHEN + "}"), "'questions' is a required property"),
        (asking("{" + WHEN + ", questions: text, rounds: 2}"), "rounds"),
        (asking("{when: {}, questions: text}"), "ask.when"),
        (asking("{when: {outcome: needs_info}, questions: text}"), "ask.when.outcome"),
        (asking("{when: {nope: [a]}, questions: text}"), "'nope', which must be a required `enum`"),
        (asking("{when: {text: [a]}, questions: text}"), "'text', which must be a required `enum`"),
        (
            asking("{" + WHEN + ", questions: text}", required="[text]"),
            "'outcome', which must be a required `enum`",
        ),
        (asking("{when: {outcome: [maybe]}, questions: text}"), "'maybe', which is not a value"),
        (asking("{" + WHEN + ", questions: nope}"), "'nope', which must be a required text field"),
        (asking("{" + WHEN + ", questions: count}"), "'count', which must be a required text"),
        (
            asking("{" + WHEN + ", questions: text}", required="[outcome]"),
            "'text', which must be a required text field",
        ),
        (
            HEAD + "steps:\n  - {id: a, type: agent, ask: {" + WHEN + ", questions: text}}\n",
            "required `enum`",
        ),
        (HEAD + "steps:\n  - {id: n, type: notify, message: hi, ask: {}}\n", "ask"),
    ],
)
def test_a_wrong_ask_makes_the_file_unusable_and_says_what_is_wrong(
    client: TestClient, tmp_path: Path, workflows: Path, text: str, complaint: str
) -> None:
    entry = only_entry(client, tmp_path, workflows, text)

    assert entry["usable"] is False
    assert complaint in entry["unusable_reason"]


def test_the_published_schema_describes_ask(client: TestClient) -> None:
    agent = client.get("/api/workflow-schema").json()["$defs"]["agent"]

    ask = agent["properties"]["ask"]

    assert ask["required"] == ["when", "questions"]
    assert set(ask["properties"]) == {"when", "questions"}
    assert ask["description"] and all(p["description"] for p in ask["properties"].values())


def test_the_published_schema_is_itself_a_valid_json_schema() -> None:
    Draft202012Validator.check_schema(files.schema())


def verifying(verify: str, step: str = "type: agent", agent: str = "") -> str:
    """A file whose one step has this `verify:`, written as flow YAML."""
    top = f"agent: {agent}\n" if agent else ""
    return HEAD + top + f"steps:\n  - {{id: a, {step}, verify: {verify}}}\n"


LINT = "{run: ruff check}"
COMMANDS = f"commands: [{LINT}]"
ELEVEN = "commands: [" + ", ".join([LINT] * 11) + "]"
TEN = "commands: [" + ", ".join([LINT] * 10) + "]"


@pytest.mark.parametrize(
    "text",
    [
        verifying(f"{{{COMMANDS}}}"),
        verifying(f"{{{TEN}, rounds: 1, minutes: 1}}"),
        verifying(f"{{{COMMANDS}, rounds: 3, minutes: 30, model: haiku}}"),
        verifying("{commands: [{run: \"echo '{{ task }}'\", dir: frontend/src}]}"),
        verifying("{commands: [{run: ls, dir: a/../b}]}"),
        verifying(f"{{{COMMANDS}, model: a-codex-model}}", agent="codex"),
        verifying(f"{{{COMMANDS}}}", "type: agent, changes_files: true"),
    ],
)
def test_a_valid_verify_block_leaves_the_file_valid(
    client: TestClient, workflows: Path, web_project: None, text: str
) -> None:
    text = text.replace("[mine]", "[web]")

    assert validate(client, workflows, text)["error"] is None


@pytest.mark.parametrize(
    ("text", "complaint"),
    [
        (verifying(f"{{{COMMANDS}}}", "type: agent, changes_files: false"), "changes_files"),
        (
            verifying(f"{{{COMMANDS}}}", "type: model, output: {type: object}"),
            "'verify' was unexpected",
        ),
        (verifying(f"{{{COMMANDS}}}", "type: notify, message: Hi"), "'verify' was unexpected"),
        (verifying(""), "it is empty"),
        (verifying("{}"), "'commands' is a required property"),
        (verifying("{rounds: 1}"), "'commands' is a required property"),
        (verifying("{commands: []}"), "commands"),
        (verifying(f"{{{ELEVEN}}}"), "commands"),
        (verifying(f"{{{COMMANDS}, rounds: 0}}"), "rounds"),
        (verifying(f"{{{COMMANDS}, rounds: 4}}"), "rounds"),
        (verifying(f"{{{COMMANDS}, minutes: 0}}"), "minutes"),
        (verifying(f"{{{COMMANDS}, minutes: 31}}"), "minutes"),
        (verifying("{commands: [{run: ls, dir: /etc}]}"), "Worktree"),
        (verifying("{commands: [{run: ls, dir: ..}]}"), "Worktree"),
        (verifying("{commands: [{run: ls, dir: a/../../b}]}"), "Worktree"),
        (verifying("{commands: [{run: ''}]}"), "run"),
        (verifying("{commands: [{dir: a}]}"), "'run' is a required property"),
        (verifying("{commands: [ls]}"), "not of type 'object'"),
        (verifying(f"{{{COMMANDS}, agent: codex}}"), "'agent' was unexpected"),
        (verifying(f"{{{COMMANDS}, grants: []}}"), "'grants' was unexpected"),
        (verifying(f"{{{COMMANDS}, limits: {{}}}}"), "'limits' was unexpected"),
        (verifying(f"{{{COMMANDS}, prompt: Fix}}"), "'prompt' was unexpected"),
        (verifying("{commands: [{run: ls, paths: [a]}]}"), "'paths' was unexpected"),
        (verifying(f"{{{COMMANDS}, model: gpt-9}}"), "offers no model 'gpt-9'"),
        (verifying(f"{{{COMMANDS}, model: opus}}", agent="codex"), "offers no model 'opus'"),
        (
            verifying(f"{{{COMMANDS}, model: opus}}", "type: agent, agent: codex"),
            "offers no model 'opus'",
        ),
    ],
)
def test_a_wrong_verify_block_makes_the_file_invalid_and_says_what_is_wrong(
    client: TestClient, workflows: Path, web_project: None, text: str, complaint: str
) -> None:
    text = text.replace("[mine]", "[web]")

    assert complaint in validate(client, workflows, text)["error"]


def test_a_verify_block_that_says_little_takes_the_defaults() -> None:
    step = {"verify": {"commands": [{"run": "ruff check"}, {"run": "ls", "dir": "web"}]}}

    verify = files.verify_of(step)

    assert (verify.rounds, verify.minutes, verify.model) == (2, 10, None)
    assert [(c.run, c.dir) for c in verify.commands] == [("ruff check", "."), ("ls", "web")]
    assert files.verify_of({}) is None


def cached(caches: str, more: str = "", names: str = "rust") -> str:
    """A file whose one Agent step names these Grants, of which `rust` has these `caches`."""
    return (
        HEAD
        + f"grants:\n  rust: {{caches: {caches}}}\n"
        + more
        + f"steps:\n  - {{id: build, type: agent, grants: [{names}]}}\n"
    )


def checked(client: TestClient, workflows: Path, text: str) -> str | None:
    make_project(client, workflows.parent, "mine")
    return validate(client, workflows, text)["error"]


def test_a_grant_may_point_variables_into_the_steps_cache(
    client: TestClient, workflows: Path
) -> None:
    text = cached(
        "{CARGO_HOME: cargo, _gomodcache2: go/mod}",
        "  modules: {caches: {CARGO_HOME: ./cargo/, GRADLE_USER_HOME: gradle}}\n",
        "rust, modules",
    )

    assert checked(client, workflows, text) is None


@pytest.mark.parametrize("name", ["'2GO'", "'GO-HOME'", "'GO HOME'", "'A=B'", "''", "'GÖ'"])
def test_a_caches_entry_that_is_no_variable_name_is_refused(
    client: TestClient, workflows: Path, name: str
) -> None:
    error = checked(client, workflows, cached(f"{{{name}: a}}"))

    assert error is not None
    assert f"Grant 'rust': the `caches` entry {name} is no variable name" in error


@pytest.mark.parametrize(
    "path", ["''", "/abs", "..", "../out", "a/../b", "'~'", "~/a", "a/$HOME", "'${X}'", "'{{a.b}}'"]
)
def test_a_caches_path_that_is_not_plain_and_relative_is_refused(
    client: TestClient, workflows: Path, path: str
) -> None:
    error = checked(client, workflows, cached(f"{{CARGO_HOME: {path}}}"))

    assert error is not None
    assert "Grant 'rust': the `caches` entry 'CARGO_HOME' has the path" in error


def test_a_caches_path_that_is_no_text_is_refused(client: TestClient, workflows: Path) -> None:
    error = checked(client, workflows, cached("{CARGO_HOME: 5}"))

    assert error is not None
    assert "grants.rust.caches.CARGO_HOME" in error


@pytest.mark.parametrize(
    "name",
    [
        *[
            "PATH",
            "HOME",
            "USER",
            "LANG",
            "TMPDIR",
            "ENV",
            "BASH_ENV",
            "SHELL",
            "ZDOTDIR",
            "GCONV_PATH",
            "LOCPATH",
            "PAGER",
            "EDITOR",
            "VISUAL",
            "RIPGREP_CONFIG_PATH",
        ],
        *[
            "MCP_TIMEOUT",
            "npm_config_cache",
            "NPM_CONFIG_CACHE",
            "Npm_Config_Cache",
            "path",
            "Home",
        ],
        *["HTTP_PROXY", "https_proxy", "ALL_PROXY", "no_proxy", "FTP_PROXY", "GRPC_PROXY"],
        *[
            "LD_PRELOAD",
            "DYLD_INSERT_LIBRARIES",
            "XDG_CACHE_HOME",
            "BASH_FUNC",
            "GIT_DIR",
            "NODE_OPTIONS",
        ],
        *[
            "NODE_PATH",
            "OPENSSL_CONF",
            "PERL5LIB",
            "PERL5OPT",
            "RUBYOPT",
            "RUBYLIB",
            "PYTHONPATH",
            "pythonhome",
        ],
        *["CLAUDE_CODE_TMPDIR", "ANTHROPIC_API_KEY", "CODEX_HOME", "OPENAI_BASE_URL", "CDECK_PORT"],
    ],
)
def test_a_caches_entry_cdeck_or_a_program_relies_on_is_refused(
    client: TestClient, workflows: Path, name: str
) -> None:
    error = checked(client, workflows, cached(f"{{{name}: a}}"))

    assert error is not None
    assert f"Grant 'rust': the `caches` entry '{name}' may not be set by a Grant" in error


def test_two_grants_of_a_step_may_not_give_a_variable_different_paths(
    client: TestClient, workflows: Path
) -> None:
    more = "  crates: {caches: {CARGO_HOME: other}}\n"

    error = checked(client, workflows, cached("{CARGO_HOME: cargo}", more, "rust, crates"))

    assert error is not None
    assert (
        "Step 'build': Grants 'rust' and 'crates' give the `caches` entry 'CARGO_HOME' "
        "different paths, 'cargo' and 'other'." in error
    )


def test_grants_of_different_steps_may_give_a_variable_different_paths(
    client: TestClient, workflows: Path
) -> None:
    text = cached("{CARGO_HOME: cargo}", "  crates: {caches: {CARGO_HOME: other}}\n")
    text += "  - {id: again, type: agent, grants: [crates]}\n"

    assert checked(client, workflows, text) is None
