"""The call with which cdeck lists the skills Codex offers: a one-shot `codex app-server`.

A stand-in script plays the handshake recorded from Codex 0.174, so Codex is never run.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from test_condensing import STAYING, all_gone, claude_that
from test_sync_timer import wait_until

from cdeck.agents.codex.skill_listing import CodexSkillLister
from cdeck.agents.skill_lister import Skill
from cdeck.session_errors import SessionHostError

pytestmark = pytest.mark.heavy


def lister(tmp_path: Path, codex: str, **options: object) -> CodexSkillLister:
    return CodexSkillLister(
        codex_command=codex, global_listing_dir=tmp_path / "global-skills", **options
    )


def skill(name: str, description: str = "", **extra: object) -> dict:
    return {
        "name": name,
        "description": description,
        "path": f"/skills/{name}/SKILL.md",
        "scope": "user",
        "enabled": True,
        **extra,
    }


def app_server(skills: list[dict], errors: list | None = None) -> str:
    """A stand-in's Python that plays the recorded handshake and records what it was sent."""
    result = {"data": [{"cwd": "ignored", "errors": errors or [], "skills": skills}]}
    return f"""
received = []
def reply(message):
    print(json.dumps(message), flush=True)
print(json.dumps({{"method": "remoteControl/status/changed", "params": {{}}}}), flush=True)
for line in sys.stdin:
    message = json.loads(line)
    received.append(message)
    (here / "record.json").write_text(
        json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd(), "received": received}})
    )
    if message.get("method") == "initialize":
        reply({{"id": message["id"], "result": {{"userAgent": "stand-in", "codexHome": "/x"}}}})
        reply({{"method": "remoteControl/status/changed", "params": {{}}}})
    elif message.get("method") == "skills/list":
        reply({{"id": message["id"], "result": json.loads({json.dumps(json.dumps(result))})}})
"""


def record(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "stand-in" / "record.json").read_text())


def codex_that(tmp_path: Path, body: str) -> str:
    path = Path(claude_that(tmp_path, body))
    return str(path.rename(path.with_name("codex")))


def test_skills_are_listed_by_name_and_description_each_once_without_the_disabled(
    tmp_path: Path,
) -> None:
    codex = codex_that(
        tmp_path,
        app_server(
            [
                skill("imagegen", "Make images.", scope="system"),
                skill("mattpocock-skills:tdd", "Test first.", pluginId="mattpocock@x"),
                skill("off", "Disabled.", enabled=False),
                skill("imagegen", "Listed twice."),
                {"name": "bare", "enabled": True},
            ]
        ),
    )

    skills = lister(tmp_path, codex).list_skills(str(tmp_path))

    assert skills == [
        Skill("imagegen", "Make images."),
        Skill("mattpocock-skills:tdd", "Test first."),
        Skill("bare", ""),
    ]


def test_the_handshake_is_initialize_initialized_then_skills_list_in_the_directory(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    codex = codex_that(tmp_path, app_server([]))

    lister(tmp_path, codex).list_skills(str(project))

    seen = record(tmp_path)
    assert seen["argv"] == ["app-server", "--listen", "stdio://"]
    methods = [m.get("method") for m in seen["received"]]
    assert methods == ["initialize", "initialized", "skills/list"]
    assert "jsonrpc" not in json.dumps(seen["received"])
    assert seen["received"][0]["params"]["clientInfo"]["name"]
    assert seen["received"][2]["params"] == {"cwds": [str(project)]}
    assert [m["id"] for m in seen["received"] if "id" in m] == [1, 2]  # no prompt, no thread


def test_global_skills_are_listed_in_an_empty_directory_of_cdecks_own(tmp_path: Path) -> None:
    codex = codex_that(tmp_path, app_server([skill("a")]))

    lister(tmp_path, codex).list_skills(None)

    directory = str(tmp_path / "global-skills")
    assert record(tmp_path)["cwd"] == directory
    assert record(tmp_path)["received"][2]["params"] == {"cwds": [directory]}
    assert list((tmp_path / "global-skills").iterdir()) == []


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("print('broken', file=sys.stderr)\nsys.exit(3)", "status 3: broken"),
        ("pass", "printed nothing"),
        (
            "print(json.dumps({'id': 1, 'error': {'code': -1, 'message': 'no way'}}), flush=True)",
            "no way",
        ),
        (
            "print('not json', flush=True)",
            "printed nothing",
        ),
    ],
    ids=["exit", "closed", "error-answer", "garbage"],
)
def test_a_listing_that_fails_says_why(tmp_path: Path, body: str, why: str) -> None:
    codex = codex_that(tmp_path, body)

    with pytest.raises(SessionHostError, match=why):
        lister(tmp_path, codex).list_skills(None)


def test_a_listing_in_a_form_not_understood_fails(tmp_path: Path) -> None:
    body = app_server([]).replace("data", "other")
    codex = codex_that(tmp_path, body)

    with pytest.raises(SessionHostError, match="does not understand"):
        lister(tmp_path, codex).list_skills(None)


def test_a_listing_that_takes_too_long_fails_and_all_it_started_is_ended(tmp_path: Path) -> None:
    codex = codex_that(tmp_path, STAYING.format(deaf=False))

    with pytest.raises(SessionHostError, match="1.0 s"):
        lister(tmp_path, codex, timeout_seconds=1.0).list_skills(None)

    all_gone(tmp_path)


def test_a_listing_told_to_stop_fails_and_all_it_started_is_ended(tmp_path: Path) -> None:
    codex = codex_that(tmp_path, STAYING.format(deaf=True))
    stop = Event()

    with ThreadPoolExecutor() as pool:
        listing = pool.submit(lister(tmp_path, codex).list_skills, None, stop)
        wait_until(lambda: (tmp_path / "stand-in" / "pids").exists())
        stop.set()

        with pytest.raises(SessionHostError, match="told to stop"):
            listing.result(timeout=5)

    all_gone(tmp_path)


def test_a_missing_working_directory_is_named(tmp_path: Path) -> None:
    codex = codex_that(tmp_path, app_server([]))

    with pytest.raises(SessionHostError, match="gone"):
        lister(tmp_path, codex).list_skills(str(tmp_path / "gone"))


def test_a_codex_that_is_not_there_lists_nothing(tmp_path: Path) -> None:
    with pytest.raises(SessionHostError, match="not installed"):
        lister(tmp_path, "no-such-codex").list_skills(None)
