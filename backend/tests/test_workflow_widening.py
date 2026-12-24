"""A save that widens a Grant or a Trigger is refused until it is confirmed (ADR-0022)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures("web_project")


def workflow(*, grants: str = "", trigger: str = "", steps: str = "") -> str:
    """A valid Workflow with one Agent step, `build`, and whatever else is given."""
    return (
        "version: 1\nprojects: [web]\n"
        + (f"trigger: {trigger}\n" if trigger else "")
        + (f"grants: {grants}\n" if grants else "")
        + "steps:\n"
        + (steps or "  - {id: build, type: agent}\n")
    )


def save(client: TestClient, path: Path, text: str, **flags: bool):
    """Save the text over the file as it is now on disk."""
    url = f"/api/workflow-files/{path.stem}"
    version = client.get(url).json()["version"]
    return client.put(url, json={"text": text, "version": version, **flags})


def on_disk(workflows: Path, text: str) -> Path:
    path = workflows / "flow.yaml"
    path.write_text(text)
    return path


def asked(client: TestClient, workflows: Path, before: str, after: str, **flags: bool) -> list[str]:
    """What a save of `after` over `before` asks to have confirmed; it must write nothing."""
    path = on_disk(workflows, before)
    response = save(client, path, after, **flags)
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "unconfirmed_widening"
    assert path.read_text() == before
    return response.json()["changes"]


def written_unasked(
    client: TestClient, workflows: Path, before: str, after: str, **flags: bool
) -> None:
    path = on_disk(workflows, before)
    response = save(client, path, after, **flags)
    assert response.status_code == 200, response.text
    assert path.read_text() == after


def test_adding_a_grant_is_refused_until_confirmed(client: TestClient, workflows: Path):
    after = workflow(grants="{net: {domains: [a.example]}}")

    changes = asked(client, workflows, workflow(), after)

    assert changes == ["Grant 'net' is added: domain 'a.example'."]
    written_unasked(client, workflows, workflow(), after, confirm_widening=True)


def test_an_added_grant_is_listed_with_all_it_gives(client: TestClient, workflows: Path):
    after = workflow(
        grants="{all: {domains: [a.example, b.example], read: [~/notes], web_tools: true,"
        " unix_sockets: true, command_minutes: 30}, nothing: {}}"
    )

    assert asked(client, workflows, workflow(), after) == [
        "Grant 'all' is added: domain 'a.example', domain 'b.example', read path '~/notes', "
        "web tools, Unix sockets, command timeout of 30 minutes.",
        "Grant 'nothing' is added.",
    ]


NARROW = (
    "{domains: [a.example], read: [~/a], web_tools: false, unix_sockets: false, command_minutes: 5}"
)


@pytest.mark.parametrize(
    ("old", "new", "change"),
    [
        (
            "domains: [a.example]",
            "domains: [a.example, b.example]",
            "Grant 'g' gains the domain 'b.example'.",
        ),
        (
            "domains: [a.example]",
            "domains: [b.example]",
            "Grant 'g' gains the domain 'b.example'.",
        ),
        ("read: [~/a]", "read: [~/a, ~/b]", "Grant 'g' gains the read path '~/b'."),
        ("web_tools: false", "web_tools: true", "Grant 'g' gains web tools."),
        ("unix_sockets: false", "unix_sockets: true", "Grant 'g' gains Unix sockets."),
        (
            "command_minutes: 5",
            "command_minutes: 7.5",
            "Grant 'g' gets a longer command timeout: 7.5 minutes.",
        ),
    ],
)
def test_widening_a_grant_is_refused_until_confirmed(
    client: TestClient, workflows: Path, old: str, new: str, change: str
):
    before = workflow(grants=f"{{g: {NARROW}}}")
    after = before.replace(old, new)

    assert asked(client, workflows, before, after) == [change]
    written_unasked(client, workflows, before, after, confirm_widening=True)


def test_a_command_timeout_where_there_was_none_is_a_longer_one(
    client: TestClient, workflows: Path
):
    before = workflow(grants="{g: {}}")
    after = workflow(grants="{g: {command_minutes: 1}}")

    assert asked(client, workflows, before, after) == [
        "Grant 'g' gets a longer command timeout: 1 minute."
    ]


# Without a command timeout Claude Code lets a command run for up to ten minutes.
@pytest.mark.parametrize(("minutes", "said"), [(1, "1 minute"), (9.5, "9.5 minutes")])
def test_removing_a_short_command_timeout_is_refused_until_confirmed(
    client: TestClient, workflows: Path, minutes: float, said: str
):
    before = workflow(grants=f"{{g: {{command_minutes: {minutes}}}}}")
    after = workflow(grants="{g: {}}")

    assert asked(client, workflows, before, after) == [
        f"Grant 'g' loses its command timeout of {said}, so a command may run longer: "
        "up to 10 minutes."
    ]
    written_unasked(client, workflows, before, after, confirm_widening=True)


@pytest.mark.parametrize("minutes", [10, 30])
def test_removing_a_command_timeout_of_ten_minutes_or_more_is_not_asked_about(
    client: TestClient, workflows: Path, minutes: int
):
    before = workflow(grants=f"{{g: {{command_minutes: {minutes}}}}}")

    written_unasked(client, workflows, before, workflow(grants="{g: {}}"))


GRANTS = "{g: {web_tools: true}, h: {unix_sockets: true}}"


def nested(grants: str) -> str:
    """Steps with an Agent step inside a branch of a Condition, naming these Grants."""
    return (
        "  - {id: look, type: gate, message: Go, answers: [go, no]}\n"
        "  - id: pick\n"
        "    type: condition\n"
        "    value: look.answer\n"
        f"    cases: {{go: [{{id: build, type: agent, grants: {grants}}}]}}\n"
        "    otherwise: []\n"
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("  - {id: build, type: agent}\n", "  - {id: build, type: agent, grants: [g]}\n"),
        (
            "  - {id: build, type: agent, grants: [h]}\n",
            "  - {id: build, type: agent, grants: [g]}\n",
        ),
        (
            "  - {id: other, type: agent, grants: [g]}\n",
            "  - {id: other, type: agent, grants: [g]}\n"
            "  - {id: build, type: agent, grants: [g]}\n",
        ),
        (nested("[]"), nested("[g]")),
    ],
)
def test_an_agent_step_naming_another_grant_is_refused_until_confirmed(
    client: TestClient, workflows: Path, old: str, new: str
):
    before = workflow(grants=GRANTS, steps=old)
    after = workflow(grants=GRANTS, steps=new)

    assert asked(client, workflows, before, after) == [
        "Agent step 'build' now names the Grant 'g'."
    ]
    written_unasked(client, workflows, before, after, confirm_widening=True)


def test_moving_a_step_or_dropping_a_grant_of_it_is_not_asked_about(
    client: TestClient, workflows: Path
):
    before = workflow(grants=GRANTS, steps=nested("[g, h]"))
    after = workflow(grants=GRANTS, steps="  - {id: build, type: agent, grants: [h]}\n")

    written_unasked(client, workflows, before, after)


@pytest.mark.parametrize(
    ("old", "new", "change"),
    [
        ("", "{label: ready}", "A Trigger is added for the label 'ready'."),
        (
            "",
            "{label: ready, enabled: false}",
            "A Trigger is added, switched off, for the label 'ready'.",
        ),
        (
            "{label: ready, enabled: false}",
            "{label: ready, enabled: true}",
            "The Trigger is switched on.",
        ),
        ("{label: ready, enabled: false}", "{label: ready}", "The Trigger is switched on."),
        ("{label: ready}", "{label: go}", "The Trigger's label changes from 'ready' to 'go'."),
    ],
)
def test_widening_a_trigger_is_refused_until_confirmed(
    client: TestClient, workflows: Path, old: str, new: str, change: str
):
    before = workflow(trigger=old)
    after = workflow(trigger=new)

    assert asked(client, workflows, before, after) == [change]
    written_unasked(client, workflows, before, after, confirm_widening=True)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("{label: ready}", "{label: Ready}"),
        ("{label: ready}", "{label: ready, enabled: false}"),
        ("{label: ready, enabled: true}", "{label: ready}"),
        ("{label: ready}", ""),
    ],
)
def test_a_trigger_that_reaches_no_further_is_not_asked_about(
    client: TestClient, workflows: Path, old: str, new: str
):
    written_unasked(client, workflows, workflow(trigger=old), workflow(trigger=new))


def test_every_change_is_listed_together(client: TestClient, workflows: Path):
    after = workflow(
        trigger="{label: ready}",
        grants="{g: {web_tools: true}}",
        steps="  - {id: build, type: agent, grants: [g]}\n",
    )

    assert asked(client, workflows, workflow(), after) == [
        "Grant 'g' is added: web tools.",
        "Agent step 'build' now names the Grant 'g'.",
        "A Trigger is added for the label 'ready'.",
    ]


def test_step_limits_and_changes_files_are_not_asked_about(client: TestClient, workflows: Path):
    before = workflow(
        steps="  - {id: build, type: agent, changes_files: false, limits: {minutes: 1}}\n"
    )
    after = workflow(
        steps="  - {id: build, type: agent, changes_files: true,"
        " limits: {minutes: 999, usd: 99, turns: 999}}\n"
    )

    written_unasked(client, workflows, before, after)


@pytest.mark.parametrize(
    "new",
    [
        "{g: {domains: [a.example, b.example], read: [~/a], web_tools: true, unix_sockets: true,"
        " command_minutes: 10}}",
        # Another order, less of everything, and a Grant removed.
        "{g: {read: [~/a], domains: [a.example], command_minutes: 5}}",
        "{g: {}}",
        "{}",
    ],
)
def test_a_save_that_widens_nothing_is_not_asked_about(
    client: TestClient, workflows: Path, new: str
):
    before = workflow(
        grants="{g: {domains: [b.example, a.example], read: [~/a], web_tools: true,"
        " unix_sockets: true, command_minutes: 10}, spare: {web_tools: true}}"
    )

    written_unasked(client, workflows, before, "# narrower\n" + workflow(grants=new))


WIDE = workflow(
    trigger="{label: ready}",
    grants="{g: {web_tools: true}}",
    steps="  - {id: build, type: agent, grants: [g]}\n",
)
ALL_OF_WIDE = [
    "Grant 'g' is added: web tools.",
    "Agent step 'build' now names the Grant 'g'.",
    "A Trigger is added for the label 'ready'.",
]


@pytest.mark.parametrize(
    "invalid",
    [
        WIDE.replace("projects: [web]", "projects: [nowhere]"),
        WIDE + "  broken: [\n",
        "just text",
        "",
    ],
)
def test_over_an_invalid_file_everything_counts_as_added(
    client: TestClient, workflows: Path, invalid: str
):
    assert asked(client, workflows, invalid, WIDE) == ALL_OF_WIDE
    written_unasked(client, workflows, invalid, WIDE, confirm_widening=True)


def test_over_a_file_that_is_not_utf8_everything_counts_as_added(
    client: TestClient, workflows: Path
):
    path = workflows / "flow.yaml"
    path.write_bytes(b"name: caf\xe9\n")

    response = save(client, path, WIDE, overwrite=True)

    assert response.json()["changes"] == ALL_OF_WIDE
    assert path.read_bytes() == b"name: caf\xe9\n"


def test_a_file_changed_on_disk_is_compared_as_it_is_now(client: TestClient, workflows: Path):
    path = on_disk(workflows, WIDE)
    body = {"text": WIDE, "version": client.get("/api/workflow-files/flow").json()["version"]}
    path.write_text(workflow())

    assert client.put("/api/workflow-files/flow", json=body).json()["reason"] == "file_changed"
    response = client.put("/api/workflow-files/flow", json=body | {"overwrite": True})

    assert response.json()["changes"] == ALL_OF_WIDE
    assert path.read_text() == workflow()


def test_invalid_text_is_said_to_be_invalid_before_what_it_widens(
    client: TestClient, workflows: Path
):
    path = on_disk(workflows, workflow())
    invalid = WIDE.replace("projects: [web]", "projects: [nowhere]")

    assert save(client, path, invalid).json()["reason"] == "invalid_workflow"
    assert asked(client, workflows, workflow(), invalid, save_anyway=True) == ALL_OF_WIDE
    written_unasked(client, workflows, workflow(), invalid, save_anyway=True, confirm_widening=True)


def test_what_can_be_read_of_invalid_text_is_compared(client: TestClient, workflows: Path):
    invalid = (
        "grants: {g: {domains: [a.example, {x: 1}], read: nope, command_minutes: soon}, h: }\n"
        "trigger: {label: 5}\n"
        "steps:\n"
        "  - nonsense\n"
        "  - {type: condition, cases: [1], otherwise: [{id: build, type: agent, grants: [g, 2]}]}\n"
    )

    assert asked(client, workflows, workflow(), invalid, save_anyway=True) == [
        "Grant 'g' is added: domain 'a.example'.",
        "Grant 'h' is added.",
        "Agent step 'build' now names the Grant 'g'.",
        "A Trigger is added for the label 5.",
    ]


@pytest.mark.parametrize(
    "invalid",
    [
        "grants: [g]\ntrigger: ready\nsteps: 3\n",
        "- grants\n",
        "grants: {g: {web_tools: true}}\n  broken: [\n",
        "grants: &g {g: *g}\n",
    ],
)
def test_text_with_nothing_to_read_is_saved_anyway_unasked(
    client: TestClient, workflows: Path, invalid: str
):
    written_unasked(client, workflows, workflow(), invalid, save_anyway=True)


def test_saving_unreadable_text_first_does_not_get_around_confirming(
    client: TestClient, workflows: Path
):
    path = on_disk(workflows, workflow())
    assert save(client, path, WIDE + "  broken: [\n", save_anyway=True).status_code == 200

    assert save(client, path, WIDE).json()["changes"] == ALL_OF_WIDE


def test_adding_or_changing_verify_commands_is_not_asked_about(client: TestClient, workflows: Path):
    step = "  - {{id: build, type: agent, verify: {{commands: [{{run: {run}}}]}}}}\n"
    added = workflow(steps=step.format(run="make lint"))

    written_unasked(client, workflows, workflow(), added)
    written_unasked(client, workflows, added, workflow(steps=step.format(run="make fmt")))


def test_an_added_grant_is_listed_with_its_caches(client: TestClient, workflows: Path):
    after = workflow(grants="{rust: {caches: {CARGO_HOME: cargo}}}")

    assert asked(client, workflows, workflow(), after) == [
        "Grant 'rust' is added: cache 'CARGO_HOME' at 'cargo'."
    ]


@pytest.mark.parametrize(
    ("new", "change"),
    [
        (
            "{CARGO_HOME: cargo, GOMODCACHE: go}",
            "Grant 'g' gains the cache 'GOMODCACHE' at 'go'.",
        ),
        ("{CARGO_HOME: crates}", "Grant 'g' moves the cache 'CARGO_HOME' to 'crates'."),
    ],
)
def test_adding_or_changing_a_cache_is_refused_until_confirmed(
    client: TestClient, workflows: Path, new: str, change: str
):
    before = workflow(grants="{g: {caches: {CARGO_HOME: cargo}}}")
    after = workflow(grants=f"{{g: {{caches: {new}}}}}")

    assert asked(client, workflows, before, after) == [change]
    written_unasked(client, workflows, before, after, confirm_widening=True)


def test_removing_a_cache_widens_nothing(client: TestClient, workflows: Path):
    before = workflow(grants="{g: {caches: {CARGO_HOME: cargo, GOMODCACHE: go}}}")

    for after in ("{g: {caches: {CARGO_HOME: cargo}}}", "{g: {}}"):
        written_unasked(client, workflows, before, workflow(grants=after))


def merging(*, resolve: str = "[]", fix_checks: str = "[]") -> str:
    return workflow(
        grants=GRANTS,
        steps="  - {id: build, type: agent}\n"
        f"  - {{id: land, type: merge, resolve: {{grants: {resolve}}}, "
        f"fix_checks: {{grants: {fix_checks}}}}}\n",
    )


@pytest.mark.parametrize("block", ["resolve", "fix_checks"])
def test_a_block_of_a_merge_step_naming_another_grant_is_refused_until_confirmed(
    client: TestClient, workflows: Path, block: str
):
    before = merging()
    after = merging(**{block: "[g]"})

    assert asked(client, workflows, before, after) == [
        f"Merge step 'land' (`{block}`) now names the Grant 'g'."
    ]
    written_unasked(client, workflows, before, after, confirm_widening=True)


def test_a_grant_the_other_block_already_names_still_counts_as_added(
    client: TestClient, workflows: Path
):
    before = merging(fix_checks="[g]")
    after = merging(resolve="[g]", fix_checks="[g]")

    assert asked(client, workflows, before, after) == [
        "Merge step 'land' (`resolve`) now names the Grant 'g'."
    ]
