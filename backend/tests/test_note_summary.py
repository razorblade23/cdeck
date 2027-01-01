"""What a Session is told of its Task's Notes: the starting prompt of a Start and of the fresh
conversation of a Continue fresh (ADR-0084).
"""

from pathlib import Path

from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from test_start import started
from test_start_comments import linked_task, prompt_of_start
from test_start_starter_skills import switch
from test_sync import REPO, make_synced_project
from test_tasks import make_task

from cdeck.agents.claude_code.launching import MAX_ARGUMENT_BYTES
from cdeck.board.note_summary import MAX_SUMMARY_BYTES

AGENT = {"X-Cdeck-Author": "agent"}


def add_note(
    client: TestClient,
    task: int,
    text: str,
    *,
    category: str | None = None,
    supersedes: list[int] | None = None,
    author: dict | None = None,
) -> int:
    body: dict = {"text": text}
    if category is not None:
        body["category"] = category
    if supersedes is not None:
        body["supersedes"] = supersedes
    headers = {**(author or {}), "X-Cdeck-Session": str(task)} if author else {}
    response = client.post(f"/api/tasks/{task}/notes", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def intro(found: str, number: int = 1) -> str:
    return (
        f"Notes on this Task: {found}. Their text is not here: read one with "
        f"`cdeck task show T-{number} --note <number>`, with the number after `Note`. In quotes "
        "is the first line of each, as its author wrote it."
    )


def test_the_prompt_gives_the_tasks_number_and_a_line_for_each_current_note(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    make_task(client, project["id"], "first")
    task = make_task(client, project["id"], "Mine", body="Do it.")
    old = add_note(client, task["id"], "Old brief", category="brief")
    spec = add_note(client, task["id"], "\n\n# Spec: a thing\n\nSECRET BODY", category="spec")
    brief = add_note(client, task["id"], "New brief", category="brief", supersedes=[old])
    plain = add_note(client, task["id"], 'Say "no"\nand more')

    prompt = prompt_of_start(client, session_host, task)

    assert prompt == "\n".join(
        [
            "Task T-2: Mine\n\nDo it.\n",
            intro("3 current (1 spec, 1 brief, 1 plain), 1 superseded", 2),
            f'- Note {spec}, spec, the user, 28 characters: "# Spec: a thing"',
            f'- Note {brief}, brief, the user, 9 characters: "New brief"',
            f'- Note {plain}, plain, the user, 17 characters: "Say \\"no\\""',
        ]
    )
    assert "SECRET" not in prompt


def test_a_starter_skill_is_given_the_number_and_the_notes(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "Mine")
    note = add_note(client, task["id"], "Found it", category="research", author=AGENT)
    switch(client, None, "review")

    started(client, task["id"], starter_skill="review")

    assert session_host.launches[-1].conversation.prompt == "\n".join(
        [
            "/review Task T-1: Mine\n",
            intro("1 current (1 research), 0 superseded"),
            f'- Note {note}, research, an Agent, 8 characters: "Found it"',
        ]
    )


def test_a_task_whose_notes_are_all_superseded_says_how_many(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "Mine")
    other = make_task(client, project["id"], "Instead")
    note = add_note(client, task["id"], "Was true")
    marked = client.patch(f"/api/notes/{note}/mark", json={"superseded_by_task_id": other["id"]})
    assert marked.status_code == 200, marked.text

    prompt = prompt_of_start(client, session_host, task)

    assert prompt == (
        "Task T-1: Mine\n\nNotes on this Task: none current, 1 superseded. "
        "`cdeck task show T-1` lists them."
    )


def test_a_first_line_is_cut_and_stripped_of_control_characters(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "Mine")
    add_note(client, task["id"], "\x1b\u202e\nBad\x1b[2J\x07\u202e\tline\u2028Next")
    add_note(client, task["id"], "y" * 5000)

    first, second = prompt_of_start(client, session_host, task).split("\n")[-2:]

    assert first.endswith(': "Bad[2J line"')
    assert second.endswith(f': "{"y" * 120}..."')


def test_many_notes_are_cut_to_the_bound_keeping_the_newest(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    task = make_task(client, project["id"], "Mine")
    for number in range(100):
        add_note(client, task["id"], f"{number:02} " + "z" * 100)

    prompt = prompt_of_start(client, session_host, task)

    summary = prompt.removeprefix("Task T-1: Mine\n\n")
    assert len(summary.encode()) <= MAX_SUMMARY_BYTES
    listed = [line for line in summary.split("\n") if line.startswith("- Note ")]
    assert '"99 ' in listed[-1]
    assert summary.endswith(
        f"{100 - len(listed)} older current Notes are not listed here: "
        "`cdeck task show T-1` prints them all."
    )


def test_the_notes_and_the_comments_share_what_the_agent_takes(
    client: TestClient, github: FakeGitHub, session_host: FakeSessionHost, tmp_path: Path
) -> None:
    project = make_synced_project(client, tmp_path)
    # A body that leaves room for the Notes' summary and for little else.
    task = linked_task(client, github, project, body="b" * (MAX_ARGUMENT_BYTES - 9000))
    for _ in range(100):
        add_note(client, task["id"], "z" * 1000)
    github.comment(REPO, 7, "x" * 5000)

    prompt = prompt_of_start(client, session_host, task)

    assert len(prompt.encode()) <= MAX_ARGUMENT_BYTES
    assert "1 more comment on this Issue on GitHub." in prompt
    assert "older current Notes are not listed here" in prompt


def test_nothing_is_said_of_notes_that_do_not_fit_at_all(
    client: TestClient, session_host: FakeSessionHost, project: dict
) -> None:
    body = "b" * (MAX_ARGUMENT_BYTES - 60)
    task = make_task(client, project["id"], "Mine", body=body)
    add_note(client, task["id"], "A Note")

    assert prompt_of_start(client, session_host, task) == f"Task T-1: Mine\n\n{body}"
