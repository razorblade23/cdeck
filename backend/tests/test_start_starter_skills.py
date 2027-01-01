"""Starting a Session with a Starter skill."""

from pathlib import Path

import pytest
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fake_skill_lister import FakeSkillLister
from fastapi.testclient import TestClient
from helpers import live_ids
from httpx2 import Response
from test_projects import make_project
from test_start import full_now, refused, start, started
from test_start_comments import HEAD, INTRO, ONE_MORE, UNREAD, block, linked_task
from test_starter_skills import switch
from test_sync import REPO
from test_tasks import board, make_task, titles

from cdeck.agents.claude_code.launching import MAX_ARGUMENT_BYTES
from cdeck.session_host import ResumedConversation

SKILL = "tools:implement"
PREFIX = f"/{SKILL} "


def prompt(session_host: FakeSessionHost) -> str:
    return session_host.launches[-1].conversation.prompt


@pytest.mark.parametrize("scope", ["global", "project"])
def test_a_chosen_skill_leads_the_prompt_of_a_local_task(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, scope: str
) -> None:
    project = make_project(client, tmp_path)
    switch(client, None if scope == "global" else project["id"], SKILL)
    task = make_task(client, project["id"], "Mine", body="Do it.\n\nTwice.")

    result = started(client, task["id"], starter_skill=SKILL)

    assert prompt(session_host) == f"/{SKILL} Task T-1: Mine\n\nDo it.\n\nTwice."
    assert (result["column"], result["has_session"]) == ("now", True)


def test_a_chosen_skill_leads_the_whole_prompt_of_a_linked_task(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    switch(client, project["id"], SKILL)
    task = linked_task(client, github, project, body="Stack trace.")
    github.comment(REPO, 7, "Mine too.")

    started(client, task["id"], starter_skill=SKILL)

    assert prompt(session_host) == (
        f"{PREFIX}{HEAD}\n\nStack trace.\n\n{INTRO}\n\n{block('Mine too.')}"
    )


@pytest.mark.parametrize("chosen", [{}, {"starter_skill": None}], ids=["absent", "null"])
def test_without_a_skill_the_prompt_is_unchanged(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, chosen: dict
) -> None:
    project = make_project(client, tmp_path)
    switch(client, None, SKILL)
    task = make_task(client, project["id"], "Mine", body="Do it.")

    started(client, task["id"], **chosen)

    assert prompt(session_host) == "Task T-1: Mine\n\nDo it."


def test_a_start_with_a_skill_does_not_ask_claude_code_for_its_skills(
    client: TestClient, session_host: FakeSessionHost, skill_lister: FakeSkillLister, tmp_path: Path
) -> None:
    # Listed by nothing: the fake Claude Code has no skills at all.
    project = make_project(client, tmp_path)
    switch(client, project["id"], "long-gone")
    task = make_task(client, project["id"], "Mine")

    started(client, task["id"], starter_skill="long-gone")

    assert prompt(session_host) == "/long-gone Task T-1: Mine"
    assert skill_lister.skill_listings == []


def test_a_skill_that_is_both_global_and_the_projects_is_accepted(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    switch(client, None, SKILL)
    switch(client, project["id"], SKILL)
    task = make_task(client, project["id"], "Mine")

    started(client, task["id"], starter_skill=SKILL)

    assert prompt(session_host) == f"{PREFIX}Task T-1: Mine"


@pytest.mark.parametrize(
    "case", ["never switched on", "switched off", "another Project's", "empty", "short name"]
)
def test_a_skill_that_is_not_switched_on_for_the_project_is_refused(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path, case: str
) -> None:
    project = make_project(client, tmp_path, "alpha")
    other = make_project(client, tmp_path, "beta")
    chosen = SKILL
    if case == "switched off":
        switch(client, project["id"], SKILL)
        switch(client, project["id"], SKILL, on=False)
    elif case == "another Project's":
        switch(client, other["id"], SKILL)
    elif case == "empty":
        chosen = ""
    elif case == "short name":
        switch(client, None, SKILL)
        chosen = "implement"
    task = make_task(client, project["id"], "Mine")

    refusal = refused(client, session_host, project["id"], task["id"], starter_skill=chosen)

    assert refusal["reason"] == "not_starter_skill"
    assert refusal["starter_skill"] == chosen
    assert live_ids(session_host) == []


def test_a_refused_skill_stops_no_session_and_swaps_nothing(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, a, _, c = full_now(client, tmp_path)
    session_host.open(a["id"])

    refusal = refused(
        client,
        session_host,
        pid,
        c["id"],
        starter_skill=SKILL,
        stop_session_task_ids=[a["id"]],
        swap_out_task_id=a["id"],
        swap_destination="later",
    )

    assert refusal["reason"] == "not_starter_skill"
    assert live_ids(session_host) == [a["id"]]


def test_a_skill_switched_off_while_the_comments_are_read_is_refused(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, project: dict
) -> None:
    switch(client, project["id"], SKILL)
    task = linked_task(client, github, project)
    github.during_fetch = lambda: switch(client, project["id"], SKILL, on=False)

    response = start(client, task["id"], starter_skill=SKILL)

    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "not_starter_skill"
    assert session_host.launches == []


def test_the_retries_after_a_full_now_and_a_busy_project_hold_the_skill(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    pid, a, _, c = full_now(client, tmp_path)
    switch(client, None, SKILL)
    session_host.open(a["id"])
    chosen: dict = {"starter_skill": SKILL}

    busy = refused(client, session_host, pid, c["id"], **chosen)
    chosen["stop_session_task_ids"] = [a["id"]]
    full = refused(client, session_host, pid, c["id"], **chosen)
    chosen.update(swap_out_task_id=a["id"], swap_destination="later")
    started(client, c["id"], **chosen)

    assert (busy["reason"], full["reason"]) == ("project_busy", "wip_limit_reached")
    assert prompt(session_host) == f"{PREFIX}Task T-3: c"
    assert titles(board(client, pid)["now"]) == ["b", "c"]


def resume(client: TestClient, task_id: int, body: dict) -> Response:
    return client.post(f"/api/tasks/{task_id}/resume", json=body)


def test_resume_sends_no_prompt_whatever_skill_it_is_sent(
    client: TestClient, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_project(client, tmp_path)
    switch(client, None, SKILL)
    task = make_task(client, project["id"], "Mine")
    started(client, task["id"], starter_skill=SKILL)
    first = session_host.launches[-1].conversation
    session_host.end(task["id"])

    response = resume(client, task["id"], {"starter_skill": SKILL})

    assert response.status_code == 200, response.text
    assert session_host.launches[-1].conversation == ResumedConversation(first.id)


@pytest.mark.parametrize("char", ["x", "é"])
@pytest.mark.parametrize("over", [0, 1], ids=["fits exactly", "a byte too long"])
def test_the_skills_bytes_leave_less_room_for_comments(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    char: str,
    over: int,
) -> None:
    skill = char * 20
    switch(client, project["id"], skill)
    comments = f"\n\n{INTRO}\n\n{block('c0')}"
    taken = len(f"/{skill} {HEAD}\n\n{comments}".encode())
    body = "b" * (MAX_ARGUMENT_BYTES - taken + over)
    task = linked_task(client, github, project, body=body)
    github.comment(REPO, 7, "c0")

    started(client, task["id"], starter_skill=skill)

    # A byte too long, and there is still room for the shorter line saying what was left out.
    said = f"\n\n{ONE_MORE}" if over else comments
    assert prompt(session_host) == f"/{skill} {HEAD}\n\n{body}{said}"
    assert len(prompt(session_host).encode()) <= MAX_ARGUMENT_BYTES


@pytest.mark.parametrize("spare", [0, 1, 17, 18, 40, 90, 120, 200])
@pytest.mark.parametrize("readable", [True, False], ids=["read", "unread"])
def test_nothing_about_comments_makes_a_prompt_with_a_skill_too_long(
    client: TestClient,
    github: FakeGitHub,
    session_host: FakeSessionHost,
    project: dict,
    spare: int,
    readable: bool,
) -> None:
    switch(client, project["id"], SKILL)
    body = "b" * (MAX_ARGUMENT_BYTES - len(f"{PREFIX}{HEAD}\n\n") - spare)
    task = linked_task(client, github, project, body=body)
    for i in range(4):
        github.comment(REPO, 7, f"c{i}")
    github.failure = None if readable else "GitHub is down."

    started(client, task["id"], starter_skill=SKILL)

    assert prompt(session_host).startswith(f"{PREFIX}{HEAD}\n\n{body}")
    assert len(prompt(session_host).encode()) <= MAX_ARGUMENT_BYTES
    if spare < len(f"\n\n{ONE_MORE}") and readable:
        assert prompt(session_host) == f"{PREFIX}{HEAD}\n\n{body}"
    if spare >= len(f"\n\n{UNREAD}") and not readable:
        assert prompt(session_host).endswith(UNREAD)
