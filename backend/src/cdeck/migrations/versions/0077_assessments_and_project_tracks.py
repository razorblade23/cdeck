"""Assessments and a Project's Tracks (ADR-0061): a Task carries a Kind, an Effort and Areas
instead of a Track, and each Project's Track list replaces its picks.

Moving over, so that every Task routes as before:

- the Kinds setting is seeded with `technical` and `human` (which keeps a description you gave
  the `human` Track), then each Track added in Settings,
  with its name and description (a Kind of the same name; an added Track named like a built-in
  Kind or the catch-all rule, `technical` or `default`, becomes the Kind and rule `<name>-track`
  instead, so that it can't take the place of the Effort rules or the catch-all);
- a Task on `trivial`, `small` or `large` gets that Effort and the Kind `technical`, one on
  `human` the Kind `human` and the Effort `small`, one on an added Track the Kind of that name and
  the Effort `small`, and an untriaged Task stays untriaged;
- a Project's Tracks become the `human` rule, one `Kind is X` rule for each added Track with a
  pick (or with a Task still on it, which then blocks as before), the three Effort rules with
  their picks (an empty pick stays, and blocks as it did), and the catch-all, set to `human`;
- a Run's recorded Track stays, with the place of its rule and the Assessment it implies;
- the Tracks setting goes.

Revision ID: 0077
Revises: 0076
"""

import json
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None

SIZED = ("trivial", "small", "large")
HUMAN = "human"
CATCH_ALL = "default"
# What an added Track's Kind and rule can't be named: a built-in Kind, or a fixed rule name.
TAKEN_NAMES = ("technical", HUMAN, CATCH_ALL, *SIZED)
BUILT_IN_TRACKS = (*SIZED, HUMAN)
# What each built-in Track and Kind is described as until it is changed.
OLD_DESCRIPTIONS = {
    "trivial": "A typo or one-line fix an Agent can just do.",
    "small": "A change that needs a short brief first, then an Agent.",
    "large": "A Task too big for one step, which is broken down first.",
    "human": "Work for you, not an Agent.",
}
PICK_COLUMNS = ("trivial_workflow", "small_workflow", "large_workflow")


def _rule(name: str, workflow: str, kinds=None, efforts=None) -> dict[str, Any]:
    return {"name": name, "workflow": workflow, "kinds": kinds, "efforts": efforts, "areas": None}


def _added_tracks(conn: sa.Connection) -> list[dict[str, Any]]:
    """The Tracks added in Settings, in the order shown, as {name, kind, description}: `kind` is
    the name of its Kind and of its rule, which is `<name>-track` when the name is taken."""
    value = conn.execute(sa.text("select value from appsetting where key = 'tracks'")).scalar()
    if not value:
        return []
    items = [item for item in json.loads(value) if item["name"] not in BUILT_IN_TRACKS]
    used = {item["name"] for item in items} | set(TAKEN_NAMES)
    added = []
    for item in items:
        kind = item["name"]
        if kind in TAKEN_NAMES:
            kind = f"{kind}-track"
            while kind in used:
                kind += "-track"
            used.add(kind)
        added.append(
            {"name": item["name"], "kind": kind, "description": item.get("description") or ""}
        )
    return added


def _human_description(conn: sa.Connection) -> str | None:
    """The description given to the built-in `human` Track, if it isn't the shipped one."""
    value = conn.execute(sa.text("select value from appsetting where key = 'tracks'")).scalar()
    for item in json.loads(value) if value else []:
        description = item.get("description")
        if item["name"] == HUMAN and description and description != OLD_DESCRIPTIONS[HUMAN]:
            return description
    return None


def _assessment(track: str, kinds: dict[str, str]) -> tuple[str, str]:
    """The Kind and Effort a Task on the Track gets; `kinds` maps an added Track to its Kind."""
    if track in SIZED:
        return "technical", track
    if track == HUMAN:
        return HUMAN, "small"
    return kinds.get(track, track), "small"


def _seed_kinds(
    conn: sa.Connection, added: list[dict[str, Any]], human_description: str | None
) -> None:
    value = conn.execute(sa.text("select value from appsetting where key = 'kinds'")).scalar()
    found = json.loads(value) if value else []
    names = {item["name"] for item in found}
    items = [
        {"name": n, "description": human_description if n == HUMAN else None}
        for n in ("technical", HUMAN)
        if n not in names
    ]
    items += [
        {"name": track["kind"], "description": track["description"]}
        for track in added
        if track["kind"] not in names
    ]
    if not items and value:
        return
    kinds = [*[i for i in found if i["name"] in ("technical", HUMAN)], *items]
    kinds += [i for i in found if i["name"] not in ("technical", HUMAN)]
    if value:
        conn.execute(
            sa.text("update appsetting set value = :v where key = 'kinds'"),
            {"v": json.dumps(kinds)},
        )
    else:
        conn.execute(
            sa.text("insert into appsetting (key, value) values ('kinds', :v)"),
            {"v": json.dumps(kinds)},
        )


def _tracks_of(
    pick_row: Any, added_picks: dict[str, str], added: list[dict[str, Any]], with_tasks: set[str]
) -> list[dict[str, Any]]:
    rules = [_rule(HUMAN, HUMAN, kinds=[HUMAN])]
    for track in added:
        pick = added_picks.get(track["name"])
        if pick or track["name"] in with_tasks:
            rules.append(_rule(track["kind"], pick or "", kinds=[track["kind"]]))
    for size in SIZED:
        rules.append(_rule(size, getattr(pick_row, f"{size}_workflow") or "", efforts=[size]))
    rules.append(_rule(CATCH_ALL, HUMAN))
    return rules


def upgrade() -> None:
    conn = op.get_bind()
    added = _added_tracks(conn)
    _seed_kinds(conn, added, _human_description(conn))
    kinds = {track["name"]: track["kind"] for track in added}

    # Projects
    op.add_column("project", sa.Column("tracks", sa.JSON(), nullable=False, server_default="[]"))
    projects = conn.execute(
        sa.text(
            "select id, trivial_workflow, small_workflow, large_workflow, "
            "added_track_workflows from project"
        )
    ).fetchall()
    for row in projects:
        added_picks = json.loads(row.added_track_workflows or "{}")
        with_tasks = {
            r[0]
            for r in conn.execute(
                sa.text("select distinct track from task where project_id = :p"), {"p": row.id}
            )
            if r[0]
        }
        rules = _tracks_of(row, added_picks, added, with_tasks)
        conn.execute(
            sa.text("update project set tracks = :t where id = :id"),
            {"t": json.dumps(rules), "id": row.id},
        )
    for column in ("added_track_workflows", *PICK_COLUMNS):
        op.drop_column("project", column)

    # Tasks
    op.add_column("task", sa.Column("kind", sa.String(), nullable=True))
    op.add_column("task", sa.Column("effort", sa.String(), nullable=True))
    op.add_column("task", sa.Column("areas", sa.JSON(), nullable=False, server_default="[]"))
    for task_id, track in conn.execute(
        sa.text("select id, track from task where track is not null")
    ).fetchall():
        kind, effort = _assessment(track, kinds)
        conn.execute(
            sa.text("update task set kind = :k, effort = :e where id = :id"),
            {"k": kind, "e": effort, "id": task_id},
        )
    for old, new in (
        ("track_source", "assessment_source"),
        ("track_run_id", "assessment_run_id"),
        ("track_reason", "assessment_reason"),
    ):
        op.execute(f"ALTER TABLE task RENAME COLUMN {old} TO {new}")
    op.execute("update task set assessment_source = 'you' where assessment_source = 'override'")
    op.drop_column("task", "track")

    # Runs
    op.add_column("run", sa.Column("track_place", sa.Integer(), nullable=True))
    op.add_column("run", sa.Column("assessment", sa.JSON(), nullable=True))
    op.execute("ALTER TABLE run RENAME COLUMN track_source TO assessment_source")
    op.execute("ALTER TABLE run RENAME COLUMN track_reason TO assessment_reason")
    op.execute("update run set assessment_source = 'you' where assessment_source = 'override'")
    places: dict[int, dict[str, int]] = {}
    for project_id, tracks in conn.execute(sa.text("select id, tracks from project")).fetchall():
        places[project_id] = {r["name"]: i for i, r in enumerate(json.loads(tracks))}
    runs = conn.execute(
        sa.text(
            "select run.id, run.track, task.project_id from run "
            "left join task on task.id = run.task_id where run.track is not null"
        )
    ).fetchall()
    for run_id, track, project_id in runs:
        kind, effort = _assessment(track, kinds)
        # The rule of an added Track is named for its Kind.
        place = places.get(project_id, {}).get(kinds.get(track, track))
        conn.execute(
            sa.text("update run set assessment = :a, track_place = :p where id = :id"),
            {
                "a": json.dumps({"kind": kind, "effort": effort, "areas": []}),
                "p": place,
                "id": run_id,
            },
        )

    conn.execute(sa.text("delete from appsetting where key = 'tracks'"))


def downgrade() -> None:
    """Back to a Track for each Task and a pick for each Track. Lossy: a Task's Track is the one
    its Assessment would most likely have been, and rules that are not the shipped ones are lost.
    """
    conn = op.get_bind()
    kinds_value = conn.execute(sa.text("select value from appsetting where key = 'kinds'")).scalar()
    added = [
        {"name": k["name"], "description": k.get("description"), "in_order": False}
        for k in (json.loads(kinds_value) if kinds_value else [])
        if k["name"] not in ("technical", HUMAN)
    ]
    kind_tracks = {a["name"] for a in added}

    # Runs
    op.drop_column("run", "assessment")
    op.drop_column("run", "track_place")
    op.execute("update run set assessment_source = 'override' where assessment_source = 'you'")
    op.execute("ALTER TABLE run RENAME COLUMN assessment_reason TO track_reason")
    op.execute("ALTER TABLE run RENAME COLUMN assessment_source TO track_source")

    # Tasks
    op.add_column("task", sa.Column("track", sa.String(), nullable=True))
    for task_id, kind, effort in conn.execute(
        sa.text("select id, kind, effort from task where kind is not null")
    ).fetchall():
        track = HUMAN if kind == HUMAN else kind if kind in kind_tracks else effort
        conn.execute(
            sa.text("update task set track = :t where id = :id"), {"t": track, "id": task_id}
        )
    op.execute("update task set assessment_source = 'override' where assessment_source = 'you'")
    for new, old in (
        ("track_source", "assessment_source"),
        ("track_run_id", "assessment_run_id"),
        ("track_reason", "assessment_reason"),
    ):
        op.execute(f"ALTER TABLE task RENAME COLUMN {old} TO {new}")
    op.drop_column("task", "areas")
    op.drop_column("task", "effort")
    op.drop_column("task", "kind")

    # Projects
    for column in PICK_COLUMNS:
        op.add_column("project", sa.Column(column, sa.String(), nullable=True))
    op.add_column(
        "project",
        sa.Column("added_track_workflows", sa.JSON(), nullable=False, server_default="{}"),
    )
    for project_id, tracks in conn.execute(sa.text("select id, tracks from project")).fetchall():
        picks: dict[str, str] = {}
        added_picks: dict[str, str] = {}
        for rule in json.loads(tracks):
            if not rule.get("workflow") or rule["workflow"] == HUMAN:
                continue
            if rule["name"] in SIZED:
                picks[f"{rule['name']}_workflow"] = rule["workflow"]
            elif rule.get("kinds") and len(rule["kinds"]) == 1 and rule["kinds"][0] in kind_tracks:
                added_picks[rule["kinds"][0]] = rule["workflow"]
        sets = ", ".join(f"{column} = :{column}" for column in picks) or "id = id"
        conn.execute(
            sa.text(f"update project set {sets}, added_track_workflows = :added where id = :id"),
            {**picks, "added": json.dumps(added_picks), "id": project_id},
        )
    op.drop_column("project", "tracks")

    if added:
        conn.execute(
            sa.text("insert into appsetting (key, value) values ('tracks', :v)"),
            {"v": json.dumps(_old_setting(added))},
        )


def _old_setting(added: list[dict[str, Any]]) -> list[dict[str, Any]]:
    built_in = [{"name": n, "description": None, "in_order": n != HUMAN} for n in (*SIZED, HUMAN)]
    return [*built_in[:3], *added, built_in[3]]
