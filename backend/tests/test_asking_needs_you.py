"""An Asking Run needs you (ADR-0021): a Notification each time a Run starts Asking, and its
place among the Runs that need you.
"""

from pathlib import Path

from fake_push_sender import FakePushSender
from fastapi.testclient import TestClient
from test_asking import answered, asking_run, returns
from test_run_notifications import sent
from test_web_push import register


def test_each_time_a_run_starts_asking_a_notification_names_the_task_and_not_the_questions(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path, push_sender: FakePushSender
) -> None:
    register(client)
    project, task, run = asking_run(client, tmp_path, workflows, claude)

    [message] = sent(push_sender)
    assert message == {
        "kind": "run",
        "event": "asking",
        "run_id": run["id"],
        "task_id": task["id"],
        "task_title": "Fix the thing",
        "project_name": project["name"],
        "text": "An Agent step has questions for you.",
        "title": f"T-{task['id']} · Fix the thing",
        "body": f"An Agent step has questions for you.\n{project['name']}",
    }

    returns(claude, {"outcome": "needs_info", "comment": "Which system?"})
    answered(client, run, "Version 2.")

    # Answering settles the first Notification (silently), then the Run asks again.
    settled = {"kind": "run", "event": "settled", "run_id": run["id"], "task_id": task["id"]}
    assert sent(push_sender, 3) == [message, settled, message]


def test_an_asking_run_is_listed_among_those_that_need_you(
    client: TestClient, tmp_path: Path, workflows: Path, claude: Path
) -> None:
    _, task, run = asking_run(client, tmp_path, workflows, claude)

    [found] = client.get("/api/desk").json()["needs_you"]

    assert (found["run_id"], found["task_id"], found["state"]) == (run["id"], task["id"], "asking")
