"""Setting up a Project's Tracks and a Task's Assessment in tests, in the terms the tests think in:
a Workflow picked for Triage and for `trivial`, `small` and `large` (Effort rules on the Kind
`technical`'s work), or for a Kind added to the Project, and a Task on one of those Tracks.
"""

from fastapi.testclient import TestClient

SIZES = ("trivial", "small", "large")


def project_of(client: TestClient, project_id: int) -> dict:
    [found] = [p for p in client.get("/api/projects").json() if p["id"] == project_id]
    return found


def rule(name: str, workflow: str, **parts: list[str] | str | None) -> dict:
    return {
        "name": name,
        "workflow": workflow,
        "kinds": None,
        "efforts": None,
        "areas": None,
        "start_when_taken_on": False,
        "merge_without_you": False,
        "priority": None if name == "human" else "normal",
    } | parts


def picks_of(client: TestClient, project_id: int) -> dict[str, str | None]:
    """The Workflow of each Track but the fixed two, by Track name, and Triage's as `triage`."""
    project = project_of(client, project_id)
    found = {
        r["name"]: r["workflow"] for r in project["tracks"] if r["name"] not in ("human", "default")
    }
    return {"triage": project["triage_workflow"], **found}


def pick(client: TestClient, project_id: int, **picks: str | None):
    """Pick a Workflow for Triage (`triage=`), for `trivial`, `small` or `large` (a rule on that
    Effort) or for an added Kind (a rule `Kind is <name>`). None takes the Track's rule out.
    """
    project = project_of(client, project_id)
    body: dict = {}
    rules = {r["name"]: r for r in project["tracks"]}
    for key, workflow in picks.items():
        if key == "triage":
            body["triage_workflow"] = workflow
        elif workflow is None:
            rules.pop(key, None)
        elif key in SIZES:
            rules[key] = rule(key, workflow, efforts=[key])
        else:
            rules[key] = rule(key, workflow, kinds=[key])
    if any(key != "triage" for key in picks):
        added = [r for n, r in rules.items() if n not in ("human", "default", *SIZES)]
        sized = [rules[n] for n in SIZES if n in rules]
        body["tracks"] = [rules["human"], *added, *sized, rules["default"]]
    return client.patch(f"/api/projects/{project_id}", json=body)


def assess(
    client: TestClient,
    task_id: int,
    kind: str = "technical",
    effort: str = "small",
    areas: list[str] | None = None,
    reason: str | None = None,
):
    body = {"kind": kind, "effort": effort, "areas": areas or [], "reason": reason}
    return client.put(f"/api/tasks/{task_id}/assessment", json=body)


def set_track(client: TestClient, task_id: int, track: str | None, reason: str | None = None):
    """Give the Task the Assessment that the Project set up by `pick` routes to the Track: the
    Effort for `trivial`, `small` and `large`, the Kind `human` for `human`, the Kind itself for an
    added one. None makes it untriaged.
    """
    if track is None:
        response = client.delete(f"/api/tasks/{task_id}/assessment")
    elif track in SIZES:
        response = assess(client, task_id, "technical", track, reason=reason)
    elif track == "human":
        response = assess(client, task_id, "human", "small", reason=reason)
    else:
        response = assess(client, task_id, track, "small", reason=reason)
    assert response.status_code == 200, response.text


def add_kinds(client: TestClient, project_id: int, **added: str):
    """Add Kinds to the Project's, each given as `name="what it is for"`."""
    kinds = project_of(client, project_id)["kinds"]
    kinds += [{"name": name, "description": text} for name, text in added.items()]
    response = client.patch(f"/api/projects/{project_id}", json={"kinds": kinds})
    assert response.status_code == 200, response.text
    return response


def tick_all(client: TestClient, project_id: int):
    """Let Runs on every Track of the Project but a `human` one merge without you."""
    tracks = project_of(client, project_id)["tracks"]
    ticked = [track | {"merge_without_you": True} for track in tracks]
    response = client.patch(f"/api/projects/{project_id}", json={"tracks": ticked})
    assert response.status_code == 200, response.text


def lanes(client: TestClient, project_id: int):
    """Two Tracks above the catch-all, none but the first letting a Run merge without you:
    `express` (Effort small) and `hold` (Kind technical), which has the large technical work.
    """
    human, *_, catch_all = project_of(client, project_id)["tracks"]
    express = rule("express", "", efforts=["small"]) | {"merge_without_you": True}
    hold = rule("hold", "", kinds=["technical"])
    catch_all = catch_all | {"merge_without_you": False}
    tracks = [human, express, hold, catch_all]
    response = client.patch(f"/api/projects/{project_id}", json={"tracks": tracks})
    assert response.status_code == 200, response.text


# The ways the Project's rules can stop allowing what `lanes` let merge.
NO_LONGER = ("box_cleared", "reordered", "condition_changed")


def no_longer(client: TestClient, project_id: int, how: str):
    human, express, hold, catch_all = project_of(client, project_id)["tracks"]
    if how == "box_cleared":
        express = express | {"merge_without_you": False}
    elif how == "condition_changed":
        express = express | {"efforts": ["large"]}
    tracks = [human, express, hold, catch_all]
    if how == "reordered":
        tracks = [human, hold, express, catch_all]
    response = client.patch(f"/api/projects/{project_id}", json={"tracks": tracks})
    assert response.status_code == 200, response.text
