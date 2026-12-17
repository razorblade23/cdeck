"""The models Codex offers, listed by `model/list` on a one-shot `codex app-server`, and the
model a Codex Session launches with.

A stand-in script plays the app-server, so Codex is never run.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_codex_agent import argv_of, launch_of
from test_codex_skill_listing import codex_that
from test_models_router import install_codex

from cdeck.agents import launcher as launcher_module
from cdeck.agents.codex import launching, model_listing
from cdeck.agents.codex.launching import CodexLauncher
from cdeck.agents.launcher import ModelChoice
from cdeck.session_errors import SessionHostError
from cdeck.session_host import NewConversation


def model(model_id: str, name: str | None = None, **extra: object) -> dict:
    return {
        "id": model_id,
        "displayName": name or model_id,
        "hidden": False,
        "isDefault": False,
        **extra,
    }


def app_server(pages: list[list[dict]], *, error: str | None = None) -> str:
    """A stand-in's Python that answers `model/list` page by page, noting each call."""
    return f"""
pages = json.loads({json.dumps(json.dumps(pages))})
with (here / "spawns.txt").open("a") as f:
    f.write("x")
for line in sys.stdin:
    message = json.loads(line)
    with (here / "received.jsonl").open("a") as f:
        f.write(json.dumps(message) + "\\n")
    if message.get("method") == "initialize":
        print(json.dumps({{"id": message["id"], "result": {{}}}}), flush=True)
    elif message.get("method") == "model/list":
        if {error!r}:
            failure = {{"message": {error!r}}}
            print(json.dumps({{"id": message["id"], "error": failure}}), flush=True)
            continue
        cursor = message["params"].get("cursor")
        index = int(cursor) if cursor else 0
        more = str(index + 1) if index + 1 < len(pages) else None
        result = {{"data": pages[index], "nextCursor": more}}
        print(json.dumps({{"id": message["id"], "result": result}}), flush=True)
"""


def received(tmp_path: Path) -> list[dict]:
    lines = (tmp_path / "stand-in" / "received.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def spawns(tmp_path: Path) -> int:
    path = tmp_path / "stand-in" / "spawns.txt"
    return len(path.read_text()) if path.exists() else 0


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", f"{tmp_path / 'stand-in'}:/usr/bin:/bin")
    monkeypatch.setattr(model_listing, "data_directory", lambda: str(tmp_path / "data"))


@pytest.mark.heavy
def test_the_visible_models_are_listed_across_pages_with_the_cursor(tmp_path: Path) -> None:
    codex_that(
        tmp_path,
        app_server(
            [
                [model("gpt-5.5", "GPT-5.5", isDefault=True), model("old", hidden=True)],
                [model("gpt-5.5-mini", "GPT-5.5 Mini"), model("gpt-5.5", "Twice")],
            ]
        ),
    )

    assert CodexLauncher().models == (
        ModelChoice("gpt-5.5", "GPT-5.5"),
        ModelChoice("gpt-5.5-mini", "GPT-5.5 Mini"),
    )
    calls = [m for m in received(tmp_path) if m.get("method") == "model/list"]
    assert [c["params"] for c in calls] == [
        {"includeHidden": False},
        {"includeHidden": False, "cursor": "1"},
    ]
    methods = [m.get("method") for m in received(tmp_path)]
    assert methods[:2] == ["initialize", "initialized"]


@pytest.mark.heavy
def test_a_model_with_no_display_name_is_labelled_by_its_id(tmp_path: Path) -> None:
    codex_that(tmp_path, app_server([[{"id": "gpt-x"}]]))

    assert CodexLauncher().models == (ModelChoice("gpt-x", "gpt-x"),)


@pytest.mark.heavy
def test_the_list_is_kept_for_a_few_minutes_and_then_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex_that(tmp_path, app_server([[model("a")]]))
    now = [1000.0]
    monkeypatch.setattr(launching.time, "monotonic", lambda: now[0])
    launcher = CodexLauncher()

    assert launcher.models == launcher.models
    assert spawns(tmp_path) == 1

    now[0] += launching.MODELS_CACHE_SECONDS - 1
    launcher.models  # noqa: B018
    assert spawns(tmp_path) == 1

    now[0] += 2
    launcher.models  # noqa: B018
    assert spawns(tmp_path) == 2


def test_a_missing_codex_gives_no_models() -> None:
    assert CodexLauncher(codex_command="no-such-codex-program").models == ()


@pytest.mark.heavy
@pytest.mark.parametrize(
    "body",
    [
        "sys.stdin.read()\nprint('Not logged in', file=sys.stderr)\nsys.exit(1)",
        "for line in sys.stdin: pass",  # never answers
        "print('not json', flush=True)\nsys.exit(0)",
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    if 'id' in m: print(json.dumps({'id': m['id'], 'result': {'data': 5}}), flush=True)",
    ],
)
def test_a_codex_that_fails_gives_no_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str
) -> None:
    monkeypatch.setattr(
        model_listing,
        "list_models",
        lambda command, original=model_listing.list_models: original(command, timeout_seconds=0.5),
    )
    codex_that(tmp_path, body)

    assert CodexLauncher().models == ()


@pytest.mark.heavy
def test_a_codex_that_refuses_the_listing_raises_for_the_listing_but_not_the_launcher(
    tmp_path: Path,
) -> None:
    codex_that(tmp_path, app_server([[]], error="not logged in"))

    with pytest.raises(SessionHostError, match="not logged in"):
        model_listing.list_models("codex")
    assert CodexLauncher().models == ()


@pytest.mark.heavy
def test_a_failed_listing_is_tried_again_soon_but_not_at_every_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [1000.0]
    monkeypatch.setattr(launching.time, "monotonic", lambda: now[0])
    launcher = CodexLauncher()
    assert launcher.models == ()  # no codex yet

    codex_that(tmp_path, app_server([[model("a")]]))
    assert launcher.models == ()
    now[0] += launching.MODELS_FAILURE_SECONDS + 1
    assert launcher.models == (ModelChoice("a", "a"),)


def test_the_launcher_protocol_has_models_as_a_property() -> None:
    assert isinstance(launcher_module.Launcher.models, property)


# The launch with a model


def test_a_launch_with_a_model_passes_it_before_the_prompt_and_the_users_arguments() -> None:
    launcher = CodexLauncher(codex_args="--search -- more", codex_command="python3")
    launch = launch_of(NewConversation(None, "Task: t"))
    argv = launcher.command(launch.__class__(**{**launch.__dict__, "model": "gpt-5.5"})).argv

    i = argv.index("-m")
    assert argv[i : i + 2] == ["-m", "gpt-5.5"]
    assert i < argv.index("--") and argv[-1] == "Task: t"


@pytest.mark.parametrize(
    "args",
    [
        "-m x",
        "--model x",
        "--model=x",
        "-mx",
        "-c model=x",
        '-c model="x"',
        "--config model=x",
        "--config=model=x",
        "-cmodel=x",
    ],
)
def test_the_models_of_the_users_arguments_are_taken_out_for_a_launch_with_a_model(
    args: str,
) -> None:
    launcher = CodexLauncher(
        codex_args=f"--search {args} -c model_provider=p", codex_command="python3"
    )
    launch = launch_of(NewConversation(None, "p"))
    argv = launcher.command(launch.__class__(**{**launch.__dict__, "model": "gpt-5.5"})).argv

    assert "x" not in argv and '"x"' not in argv and "model=x" not in " ".join(argv)
    assert argv.count("-m") == 1
    assert "--search" in argv
    assert "model_provider=p" in argv


def test_with_no_model_the_users_arguments_are_left_alone() -> None:
    argv = argv_of(NewConversation(None, "p"), "-m x -c model=y")

    assert "-m" in argv and "x" in argv and "model=y" in argv


def test_what_follows_a_double_dash_is_not_an_option() -> None:
    launcher = CodexLauncher(codex_args="-- -m x", codex_command="python3")
    launch = launch_of(NewConversation(None, "p"))
    argv = launcher.command(launch.__class__(**{**launch.__dict__, "model": "m"})).argv

    assert argv[argv.index("--") :][:3] == ["--", "-m", "x"]


@pytest.mark.heavy
def test_the_models_endpoint_and_default_model_use_the_live_list(
    tmp_path: Path, client: TestClient
) -> None:
    codex_that(tmp_path, app_server([[model("gpt-5.5", "GPT-5.5")]]))
    install_codex(client, CodexLauncher())

    codex = next(a for a in client.get("/api/models").json()["agents"] if a["key"] == "codex")
    assert codex["models"] == [{"id": "gpt-5.5", "label": "GPT-5.5"}]
    assert (
        client.put("/api/default-model", json={"agent": "codex", "model": "gpt-5.5"}).status_code
        == 204
    )
    refused = client.put("/api/default-model", json={"agent": "codex", "model": "nope"})
    assert refused.status_code == 422


def test_the_models_endpoint_has_an_empty_list_for_a_codex_that_fails(client: TestClient) -> None:
    install_codex(client, CodexLauncher(codex_command="no-such-codex-program"))

    response = client.get("/api/models")

    assert response.status_code == 200
    codex = next(a for a in response.json()["agents"] if a["key"] == "codex")
    assert codex["models"] == []
