import json
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from fake_github import FakeGitHub
from fake_session_host import FakeSessionHost
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, event, inspect, text
from test_numbering import LATEST_MIGRATION
from test_projects import make_project
from test_tasks import make_task

from cdeck.config import Settings
from cdeck.db import MIGRATIONS_DIR, make_engine
from cdeck.main import create_app

TABLES = {
    "project",
    "task",
    "idea",
    "dismissal",
    "starterskill",
    "vapidkeypair",
    "pushsubscription",
    "run",
    "step",
    "attempt",
    "appsetting",
    "note",
}


def _step_1_database(url: str, working_dir: Path) -> None:
    """A database as step 1 left it: revision 0001 with a Project and two Tasks."""
    engine = make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0001")
        conn.execute(
            text(
                "insert into project "
                "(id, name, working_dir, github_repo, archived, created_at, updated_at) "
                "values (1, 'p', :dir, 'octo/p', 0, '2026-01-01', '2026-01-01')"
            ),
            {"dir": str(working_dir)},
        )
        for position, title in enumerate(["first", "second"]):
            conn.execute(
                text(
                    'insert into task (project_id, title, "column", position, created_at, '
                    "updated_at) values (1, :title, 'later', :position, '2026-01-01', "
                    "'2026-01-01')"
                ),
                {"title": title, "position": position},
            )
    engine.dispose()


def test_a_step_1_database_keeps_its_tasks_as_local_tasks(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    _step_1_database(url, tmp_path)
    github = FakeGitHub()
    github.open_issue("octo/p", 1, "from GitHub")

    with TestClient(
        create_app(Settings(database_url=url), github=github, session_host=FakeSessionHost())
    ) as client:
        before = client.get("/api/projects/1/board").json()["later"]
        assert [(t["title"], t["issue_number"], t["issue_url"]) for t in before] == [
            ("first", None, None),
            ("second", None, None),
        ]
        assert [t["has_conversation"] for t in before] == [False, False]
        assert [t["handoff_note"] for t in before] == [None, None]
        assert client.get("/api/projects").json()[0]["parallel_sessions"] is False

        never_synced = {"last_synced_at": None, "last_error": None}
        assert client.get("/api/projects/1/board").json()["sync_status"] == never_synced

        assert client.post("/api/projects/1/sync").status_code == 200

        assert client.get("/api/projects/1/board").json()["sync_status"] != never_synced
        synced = client.get("/api/projects/1/board").json()
        assert [t["title"] for t in synced["later"]] == ["first", "second"]
        assert [t["title"] for t in synced["intake"]] == ["from GitHub"]

        assert client.delete(f"/api/tasks/{synced['intake'][0]['id']}").status_code == 204
        client.post("/api/projects/1/sync")
        remaining = client.get("/api/projects/1/board").json()
        assert [t["title"] for t in remaining["later"]] == ["first", "second"]
        assert remaining["intake"] == []  # Dismissed, so it stays away


def test_projects_already_sharing_a_repo_are_not_altered_and_stay_editable(
    tmp_path: Path,
) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    _step_1_database(url, tmp_path)
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into project "
                "(id, name, working_dir, github_repo, archived, created_at, updated_at) "
                "values (2, 'q', :dir, 'Octo/P', 0, '2026-01-01', '2026-01-01')"
            ),
            {"dir": str(tmp_path)},
        )
    engine.dispose()

    with TestClient(
        create_app(Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost())
    ) as client:
        assert [p["github_repo"] for p in client.get("/api/projects").json()] == [
            "octo/p",
            "Octo/P",
        ]

        # The edit form always sends the repo, changed or not.
        for repo in ("Octo/P", "octo/P"):
            response = client.patch("/api/projects/2", json={"name": "r", "github_repo": repo})
            assert response.status_code == 200, response.text


def _version(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return [row[0] for row in conn.execute(text("select version_num from alembic_version"))]


def test_startup_migrates_empty_in_memory_database(client: TestClient) -> None:
    engine = client.app.state.engine
    assert set(inspect(engine).get_table_names()) >= TABLES
    assert _version(engine) == [LATEST_MIGRATION]


def test_startup_creates_schema_in_empty_database_file(tmp_path: Path) -> None:
    db_file = tmp_path / "cdeck.db"
    assert not db_file.exists()

    with TestClient(
        create_app(Settings(database_url=f"sqlite:///{db_file}"), session_host=FakeSessionHost())
    ) as client:
        assert set(inspect(client.app.state.engine).get_table_names()) >= TABLES


def test_restarting_against_up_to_date_database_changes_nothing(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"

    with TestClient(
        create_app(Settings(database_url=url), session_host=FakeSessionHost())
    ) as first:
        with first.app.state.engine.begin() as conn:
            conn.execute(
                text(
                    "insert into project (name, working_dir, archived, created_at, updated_at) "
                    "values ('p', '/tmp', 0, '2026-01-01', '2026-01-01')"
                )
            )
        before = _version(first.app.state.engine)

    with TestClient(
        create_app(Settings(database_url=url), session_host=FakeSessionHost())
    ) as second:
        engine = second.app.state.engine
        assert _version(engine) == before
        with engine.connect() as conn:
            assert conn.execute(text("select count(*) from project")).scalar() == 1


def _database_with_closed_linked_tasks(url: str, working_dir: Path) -> None:
    """A database from before close times were kept (revision 0010), with Linked Tasks whose
    Issues Sync recorded as closed: #1 dragged out of Done into Next, #2 in Done.
    """
    engine = make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0010")
        conn.execute(
            text(
                "insert into project (id, name, working_dir, github_repo, archived, "
                "parallel_sessions, created_at, updated_at) "
                "values (1, 'p', :dir, 'octo/p', 0, 0, '2026-01-01', '2026-01-01')"
            ),
            {"dir": str(working_dir)},
        )
        for number, column, finished_at in ((1, "next", None), (2, "done", "2026-01-02 00:00:00")):
            conn.execute(
                text(
                    'insert into task (project_id, title, "column", position, finished_at, '
                    "issue_number, issue_state, issue_labels, issue_url, created_at, updated_at) "
                    "values (1, :title, :column, 0, :finished_at, :number, 'closed', '[]', :url, "
                    "'2026-01-01', '2026-01-01')"
                ),
                {
                    "title": f"issue {number}",
                    "column": column,
                    "finished_at": finished_at,
                    "number": number,
                    "url": f"https://github.com/octo/p/issues/{number}",
                },
            )
    engine.dispose()


def test_tasks_already_recorded_as_closed_move_only_on_a_later_reclose(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    _database_with_closed_linked_tasks(url, tmp_path)
    github = FakeGitHub()
    for number in (1, 2):
        github.open_issue("octo/p", number, f"issue {number}")
        github.close_issue("octo/p", number, "not_planned", datetime(2026, 2, 3, tzinfo=UTC))

    with TestClient(
        create_app(Settings(database_url=url), github=github, session_host=FakeSessionHost())
    ) as client:

        def places() -> dict[int, tuple[str, int, str | None]]:
            state = client.get("/api/projects/1/board", params={"all_done": True}).json()
            return {
                t["issue_number"]: (t["column"], t["position"], t["finished_at"])
                for column in ("now", "next", "later", "done")
                for t in state[column]
            }

        before = places()
        assert before.keys() == {1, 2}

        for _ in range(2):
            assert client.post("/api/projects/1/sync").json()["last_error"] is None
            assert places() == before

        github.reopen_issue("octo/p", 1)
        github.close_issue("octo/p", 1, "not_planned", datetime(2026, 4, 5, tzinfo=UTC))
        github.reopen_issue("octo/p", 2)
        github.close_issue("octo/p", 2, "completed", datetime(2026, 4, 5, tzinfo=UTC))
        client.post("/api/projects/1/sync")

        after = places()
        assert after.keys() == {1, 2}  # closed as not planned, a Task goes to Done too
        for column, _, finished_at in after.values():
            assert column == "done"
            assert finished_at.startswith("2026-04-05T00:00:00")


def _database_with_a_label_cdeck_wrote(url: str, working_dir: Path) -> None:
    """A database from before it was kept when a write succeeded (revision 0021), with a Linked
    Task and a record of `needs-triage` as written to its Issue, which no Sync has seen there.
    """
    engine = make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0021")
        conn.execute(
            text(
                "insert into project (id, name, working_dir, github_repo, archived, "
                "parallel_sessions, last_synced_at, created_at, updated_at) "
                "values (1, 'mine', :dir, 'octo/p', 0, 0, '2026-01-01', '2026-01-01', "
                "'2026-01-01')"
            ),
            {"dir": str(working_dir)},
        )
        conn.execute(
            text(
                'insert into task (project_id, title, "column", position, issue_number, '
                "issue_state, issue_labels, issue_url, created_at, updated_at) "
                "values (1, 'issue 1', 'later', 0, 1, 'open', '[]', "
                "'https://github.com/octo/p/issues/1', '2026-01-01', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "insert into ownlabel (project_id, issue_number, label, created_at) "
                "values (1, 1, 'needs-triage', '2026-01-01')"
            )
        )
    engine.dispose()


def test_tasks_from_before_tracks_are_untriaged(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    _database_with_a_label_cdeck_wrote(url, tmp_path)  # a Task at revision 0021, before Tracks

    with TestClient(
        create_app(Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost())
    ) as client:
        [task] = client.get("/api/projects/1/board").json()["later"]

    assert (task["kind"], task["effort"], task["areas"], task["track"]) == (None, None, [], None)
    assert (task["assessment_source"], task["assessment_run_id"], task["assessment_reason"]) == (
        None,
        None,
        None,
    )


def test_track_sources_from_before_one_vocabulary_are_renamed(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    _database_with_a_label_cdeck_wrote(url, tmp_path)
    engine = make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0033")
        for source in ("run", "user"):
            conn.execute(
                text(
                    'insert into task (project_id, title, "column", position, issue_state, '
                    "issue_labels, track, track_source, created_at, updated_at) "
                    "values (1, :title, 'later', 1, 'open', '[]', 'small', :source, "
                    "'2026-01-01', '2026-01-01')"
                ),
                {"title": source, "source": source},
            )
    engine.dispose()

    with TestClient(
        create_app(Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost())
    ) as client:
        tasks = client.get("/api/projects/1/board").json()["later"]

    assert {t["title"]: t["assessment_source"] for t in tasks if t["kind"]} == {
        "run": "triage",
        "user": "you",
    }


def test_projects_from_before_picks_have_none(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    _database_with_a_label_cdeck_wrote(url, tmp_path)  # a Project at revision 0021

    with TestClient(
        create_app(Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost())
    ) as client:
        [project] = client.get("/api/projects").json()

    assert project["triage_workflow"] is None
    assert [(t["name"], t["workflow"]) for t in project["tracks"]] == [
        ("human", "human"),
        ("trivial", ""),
        ("small", ""),
        ("large", ""),
        ("default", "human"),
    ]


def _migrate(engine: Engine, revision: str, *, down: bool = False) -> None:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        (command.downgrade if down else command.upgrade)(config, revision)


def _columns(engine: Engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def _insert(conn: Connection, table: str, **values: object) -> None:
    """Insert a row, filling every other column that takes no null with a placeholder."""
    for column in inspect(conn).get_columns(table):
        if column["nullable"] or column["default"] is not None or column["name"] in values:
            continue
        if column["name"] != "id":
            values[column["name"]] = 0
    names = ", ".join(f'"{name}"' for name in values)
    marks = ", ".join(f":{name}" for name in values)
    conn.execute(text(f"insert into {table} ({names}) values ({marks})"), values)


def test_the_task_number_migration_numbers_every_task_by_its_id(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0082")
    with engine.begin() as conn:
        for project, name in ((1, "atlas"), (2, "borealis")):
            _insert(conn, "project", id=project, name=name, working_dir=str(tmp_path))
        for task_id, project in ((5, 1), (6, 2), (9, 1)):
            _insert(conn, "task", id=task_id, project_id=project, title=f"t{task_id}")
        _insert(conn, "run", id=1, task_id=5, dropped_blocker_id=9)
        _insert(conn, "run", id=2, task_id=6)

    _migrate(engine, "0083")

    with engine.begin() as conn:
        rows = conn.execute(text("select id, project_id, number from task order by id")).all()
        assert rows == [(5, 1, 5), (6, 2, 6), (9, 1, 9)]
        runs = conn.execute(text("select id, dropped_blocker_number from run order by id")).all()
        assert runs == [(1, 9), (2, None)]
        # `task` was not rebuilt: a deleted Task's id is still not given out again.
        conn.execute(text("delete from task where id = 9"))
        _insert(conn, "task", project_id=1, title="next")
        assert conn.execute(text("select max(id) from task")).scalar() == 10
    [index] = [i for i in inspect(engine).get_indexes("task") if i["name"].endswith("_number")]
    assert index["unique"] and index["column_names"] == ["project_id", "number"]

    _migrate(engine, "0082", down=True)
    assert "number" not in _columns(engine, "task")
    engine.dispose()


def test_the_task_counter_starts_each_project_above_every_id_ever_given(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0083")
    with engine.begin() as conn:
        for project, name in ((1, "atlas"), (2, "borealis")):
            _insert(conn, "project", id=project, name=name, working_dir=str(tmp_path))
        for task_id in (5, 9, 12):
            _insert(conn, "task", id=task_id, project_id=1, number=task_id, title=f"t{task_id}")
        conn.execute(text("delete from task where id in (9, 12)"))  # the newest, deleted

    _migrate(engine, "0084")

    with engine.begin() as conn:
        counters = conn.execute(text("select next_task_number from project order by id")).all()
        assert counters == [(13,), (13,)]  # also `borealis`, which has no Task
        assert conn.execute(text("select id, number from task")).all() == [(5, 5)]
        # `task` was not rebuilt: a deleted Task's id is still not given out again.
        _insert(conn, "task", project_id=1, title="next")
        assert conn.execute(text("select max(id) from task")).scalar() == 13

    _migrate(engine, "0083", down=True)
    assert "next_task_number" not in _columns(engine, "project")
    engine.dispose()


def test_the_task_counter_starts_at_1_where_no_task_was_ever_made(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0083")
    with engine.begin() as conn:
        conn.execute(text("delete from sqlite_sequence where name = 'task'"))
        _insert(conn, "project", id=1, name="atlas", working_dir=str(tmp_path))

    _migrate(engine, "0084")

    with engine.begin() as conn:
        assert conn.execute(text("select next_task_number from project")).scalar() == 1
    engine.dispose()


def test_the_model_choice_migration_upgrades_and_downgrades(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0034")
    assert "appsetting" not in inspect(engine).get_table_names()

    _migrate(engine, "0035")
    assert "model" in _columns(engine, "task")
    assert "model" in _columns(engine, "run")
    assert _columns(engine, "appsetting") == {"key", "value"}
    with engine.begin() as conn:
        conn.execute(text("insert into appsetting (key, value) values ('default_model', 'opus')"))

    _migrate(engine, "0034", down=True)
    assert _version(engine) == ["0034"]
    assert "model" not in _columns(engine, "task")
    assert "model" not in _columns(engine, "run")
    assert "appsetting" not in inspect(engine).get_table_names()

    _migrate(engine, "0035")
    assert _version(engine) == ["0035"]
    engine.dispose()


def test_the_starter_skill_agent_migration_keeps_existing_skills_for_claude_code(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0040")
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into project (id, name, working_dir, archived, created_at, updated_at) "
                "values (1, 'p', :dir, 0, '2026-01-01', '2026-01-01')"
            ),
            {"dir": str(tmp_path)},
        )
        conn.execute(text("insert into starterskill (project_id, name) values (null, 'review')"))
        conn.execute(text("insert into starterskill (project_id, name) values (1, 'review')"))

    _migrate(engine, "0041")
    with engine.begin() as conn:
        rows = conn.execute(text("select project_id, name, agent from starterskill")).all()
        assert sorted(rows, key=str) == sorted(
            [(None, "review", "claude-code"), (1, "review", "claude-code")], key=str
        )
        # The same name is now a Starter skill of each Agent, globally and of the Project.
        for project in ("null", "1"):
            conn.execute(
                text(
                    "insert into starterskill (project_id, name, agent) "
                    f"values ({project}, 'review', 'codex')"
                )
            )

    _migrate(engine, "0040", down=True)
    assert "agent" not in _columns(engine, "starterskill")
    with engine.connect() as conn:
        # Only Claude Code's remain, so the old unique indexes hold.
        assert conn.execute(text("select count(*) from starterskill")).scalar() == 2
    engine.dispose()


def test_the_run_model_agent_migration_makes_an_existing_model_claude_codes(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0041")
    with engine.begin() as conn:
        required = [
            row
            for row in conn.execute(text("pragma table_info(run)")).all()
            if row.notnull and row.dflt_value is None and row.name != "id"
        ]
        names = ", ".join(["id", "model"] + [row.name for row in required])
        marks = ", ".join([":id", ":model"] + [f":{row.name}" for row in required])
        fill = {row.name: 1 if row.type in ("INTEGER", "BOOLEAN") else "x" for row in required}
        for run_id, model in ((1, "sonnet"), (2, None)):
            conn.execute(
                text(f"insert into run ({names}) values ({marks})"),
                {"id": run_id, "model": model, **fill},
            )

    _migrate(engine, "0042")
    with engine.connect() as conn:
        rows = conn.execute(text("select id, model_agent from run order by id")).all()
    assert rows == [(1, "claude-code"), (2, None)]

    _migrate(engine, "0041", down=True)
    assert "model_agent" not in _columns(engine, "run")
    engine.dispose()


def test_the_activity_line_migration_adds_and_drops_the_attempt_columns(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0042")
    assert "activity_line" not in _columns(engine, "attempt")

    _migrate(engine, "0043")
    assert {"activity_line", "activity_at"} <= set(_columns(engine, "attempt"))

    _migrate(engine, "0042", down=True)
    assert "activity_line" not in _columns(engine, "attempt")
    assert "activity_at" not in _columns(engine, "attempt")
    engine.dispose()


def test_the_ignore_rules_migration_adds_and_drops_the_attempt_column(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0043")
    assert "ignore_rules_before" not in _columns(engine, "attempt")

    _migrate(engine, "0044")
    assert "ignore_rules_before" in _columns(engine, "attempt")

    _migrate(engine, "0043", down=True)
    assert "ignore_rules_before" not in _columns(engine, "attempt")
    engine.dispose()


def test_the_project_colour_migration_adds_and_drops_the_project_column(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0044")
    assert "colour" not in _columns(engine, "project")

    _migrate(engine, "0045")
    assert "colour" in _columns(engine, "project")

    _migrate(engine, "0044", down=True)
    assert "colour" not in _columns(engine, "project")
    engine.dispose()


def test_the_busy_tasks_migration_adds_and_drops_the_attempt_column(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0045")
    assert "busy_tasks_before" not in _columns(engine, "attempt")

    _migrate(engine, "0046")
    assert "busy_tasks_before" in _columns(engine, "attempt")

    _migrate(engine, "0045", down=True)
    assert "busy_tasks_before" not in _columns(engine, "attempt")
    engine.dispose()


def test_the_stopping_agent_migration_adds_and_drops_the_column_and_old_rows_change_files(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0046")
    assert "changes_files" not in _columns(engine, "stoppingagent")
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into stoppingagent (id, project_id, supervisor_pid, directory) "
                "values (1, 1, 7, '/gone')"
            )
        )

    _migrate(engine, "0047")
    with engine.begin() as conn:
        assert conn.execute(text("select changes_files from stoppingagent")).scalar_one() == 1

    _migrate(engine, "0046", down=True)
    assert "changes_files" not in _columns(engine, "stoppingagent")
    engine.dispose()


def _insert(conn, table: str, **given: object) -> None:  # noqa: ANN001
    """Insert a row, filling the other required columns with placeholders."""
    required = [
        row
        for row in conn.execute(text(f"pragma table_info({table})")).all()
        if row.notnull and row.dflt_value is None and not row.pk and row.name not in given
    ]
    values = {
        **given,
        **{r.name: 1 if r.type in ("INTEGER", "BOOLEAN") else "2026-01-01" for r in required},
    }
    names = ", ".join(f'"{name}"' for name in values)
    marks = ", ".join(f":{name}" for name in values)
    conn.execute(text(f"insert into {table} ({names}) values ({marks})"), values)


def _database_before_task_numbers(engine: Engine) -> None:
    """Revision 0047 with a Project, Tasks 1 and 2, an Idea, and Runs, a stopping Agent, a Trigger
    note and an Attempt that name Tasks 3 to 6, which were deleted before.
    """
    _migrate(engine, "0047")
    with engine.begin() as conn:
        _insert(conn, "project", id=1, name="p", working_dir="/x")
        _insert(conn, "idea", id=1, text="an idea", project_id=1)
        _insert(conn, "task", id=1, project_id=1, title="first", source_idea_id=1, issue_number=9)
        _insert(conn, "task", id=2, project_id=1, title="second", handoff_text="note")
        _insert(conn, "run", id=1, task_id=2)
        _insert(conn, "run", id=2, task_id=2)
        conn.execute(text("update run set task_id = 2"))
        _insert(conn, "stoppingagent", id=1, project_id=1, task_id=3, supervisor_pid=7)
        _insert(conn, "triggernote", id=1, task_id=4)
        _insert(conn, "step", id=1, run_id=1, position=0)
        _insert(conn, "attempt", id=1, step_id=1, busy_tasks_before="[5, 6]")


def _foreign_keys_enforced(dbapi_connection, _record) -> None:  # noqa: ANN001
    dbapi_connection.execute("pragma foreign_keys=ON")


def _task_numbers_upgrade(tmp_path: Path, *, enforced: bool) -> Engine:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    if enforced:
        event.listen(engine, "connect", _foreign_keys_enforced)
    _database_before_task_numbers(engine)
    _migrate(engine, "0048")
    return engine


def test_the_task_numbers_migration_keeps_every_row_and_index(tmp_path: Path) -> None:
    engine = _task_numbers_upgrade(tmp_path, enforced=False)

    assert _version(engine) == ["0048"]
    with engine.connect() as conn:
        tasks = conn.execute(
            text(
                "select id, title, source_idea_id, issue_number, handoff_text from task order by id"
            )
        ).all()
        assert tasks == [(1, "first", 1, 9, None), (2, "second", None, None, "note")]
        assert conn.execute(text("select count(*) from run where task_id = 2")).scalar() == 2
        assert conn.execute(text("select count(*) from idea")).scalar() == 1
        assert conn.execute(text("select count(*) from attempt")).scalar() == 1
        assert conn.execute(text("select count(*) from stoppingagent")).scalar() == 1
        sql = conn.execute(text("select sql from sqlite_master where name = 'task'")).scalar()
    assert "AUTOINCREMENT" in sql
    assert "FOREIGN KEY(project_id) REFERENCES project (id)" in sql
    assert "FOREIGN KEY(source_idea_id) REFERENCES idea (id)" in sql
    indexes = {i["name"]: i["unique"] for i in inspect(engine).get_indexes("task")}
    assert indexes == {"ix_task_project_id": 0, "ix_task_project_issue": 1}
    # The tables that name Tasks still do, not a renamed or dropped copy.
    run_sql = _table_sql(engine, "run")
    assert "REFERENCES task (id)" in run_sql
    engine.dispose()


def _table_sql(engine: Engine, table: str) -> str:
    with engine.connect() as conn:
        return conn.execute(
            text("select sql from sqlite_master where name = :t"), {"t": table}
        ).scalar_one()


def test_the_task_numbers_migration_leaves_other_rows_alone_where_foreign_keys_are_enforced(
    tmp_path: Path,
) -> None:
    engine = _task_numbers_upgrade(tmp_path, enforced=True)

    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from task")).scalar() == 2
        assert conn.execute(text("select count(*) from run")).scalar() == 2
        assert conn.execute(text("pragma foreign_key_check")).all() == []
    engine.dispose()


def test_a_task_number_in_leftover_rows_is_never_given_to_a_new_task(tmp_path: Path) -> None:
    engine = _task_numbers_upgrade(tmp_path, enforced=False)

    with engine.begin() as conn:
        _insert(conn, "task", project_id=1, title="new")
        # Tasks 5 and 6 were named only in an Attempt's busy Tasks.
        assert conn.execute(text("select max(id) from task")).scalar() == 7
        conn.execute(text("delete from task where id = 7"))
        _insert(conn, "task", project_id=1, title="newer")
        assert conn.execute(text("select max(id) from task")).scalar() == 8
    engine.dispose()


def test_a_deleted_tasks_number_is_not_reused_after_a_restart(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"

    def app() -> TestClient:
        return TestClient(
            create_app(
                Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost()
            )
        )

    with app() as client:
        project = make_project(client, tmp_path)
        first = make_task(client, project["id"], "a")
        assert client.delete(f"/api/tasks/{first['id']}").status_code == 204
        right_away = make_task(client, project["id"], "b")
    with app() as client:
        after_restart = make_task(client, project["id"], "c")

    assert right_away["id"] == first["id"] + 1
    assert after_restart["id"] == first["id"] + 2


def test_the_task_numbers_migration_downgrades(tmp_path: Path) -> None:
    engine = _task_numbers_upgrade(tmp_path, enforced=False)

    _migrate(engine, "0047", down=True)
    assert "AUTOINCREMENT" not in _table_sql(engine, "task")
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from task")).scalar() == 2
    assert {i["name"] for i in inspect(engine).get_indexes("task")} == {
        "ix_task_project_id",
        "ix_task_project_issue",
    }
    engine.dispose()


def test_the_task_label_migration_adds_and_drops_the_table(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0048")
    assert "tasklabel" not in inspect(engine).get_table_names()

    _migrate(engine, "0049")
    assert {"id", "task_id", "name", "key", "origin", "created_at"} == set(
        _columns(engine, "tasklabel")
    )

    _migrate(engine, "0048", down=True)
    assert "tasklabel" not in inspect(engine).get_table_names()
    engine.dispose()


def test_the_notes_migration_adds_and_drops_the_table(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0049")
    assert "note" not in inspect(engine).get_table_names()

    _migrate(engine, "0050")
    assert {"id", "task_id", "author", "text", "created_at", "edited_at"} == set(
        _columns(engine, "note")
    )

    _migrate(engine, "0049", down=True)
    assert "note" not in inspect(engine).get_table_names()
    engine.dispose()


def test_the_labels_copied_migration_adds_and_drops_the_column(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0050")
    assert "labels_copied" not in _columns(engine, "task")

    _migrate(engine, "0051")
    assert "labels_copied" in _columns(engine, "task")

    _migrate(engine, "0050", down=True)
    assert "labels_copied" not in _columns(engine, "task")
    engine.dispose()


def test_the_child_tasks_migration_adds_and_drops_the_parent_column(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0051")
    assert "parent_id" not in _columns(engine, "task")

    _migrate(engine, "0052")
    assert "parent_id" in _columns(engine, "task")

    _migrate(engine, "0051", down=True)
    assert "parent_id" not in _columns(engine, "task")
    engine.dispose()


def test_the_claims_migration_adds_and_drops_the_table(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0055")
    assert "taskclaim" not in inspect(engine).get_table_names()

    _migrate(engine, "0056")
    assert "taskclaim" in inspect(engine).get_table_names()

    _migrate(engine, "0055", down=True)
    assert "taskclaim" not in inspect(engine).get_table_names()
    engine.dispose()


def test_the_run_task_text_migration_adds_and_drops_the_columns(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0056")
    assert not {"task_body", "task_notes"} & set(_columns(engine, "run"))

    _migrate(engine, "0057")
    assert {"task_body", "task_notes"} <= set(_columns(engine, "run"))

    _migrate(engine, "0056", down=True)
    assert not {"task_body", "task_notes"} & set(_columns(engine, "run"))
    engine.dispose()


def test_the_run_written_notes_migration_adds_and_drops_the_columns(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0057")
    assert not {"run_id", "step_key"} & set(_columns(engine, "note"))
    assert "run_id" not in _columns(engine, "tasklabel")

    _migrate(engine, "0058")
    assert {"run_id", "step_key"} <= set(_columns(engine, "note"))
    assert "run_id" in _columns(engine, "tasklabel")

    _migrate(engine, "0057", down=True)
    assert not {"run_id", "step_key"} & set(_columns(engine, "note"))
    assert "run_id" not in _columns(engine, "tasklabel")
    engine.dispose()


def test_the_merged_pull_request_migration_adds_and_drops_the_column(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0058")
    assert "merged_pull_request_url" not in _columns(engine, "task")

    _migrate(engine, "0059")
    assert {"merged_pull_request_url", "left_done_at"} <= set(_columns(engine, "task"))

    _migrate(engine, "0058", down=True)
    assert not {"merged_pull_request_url", "left_done_at"} & set(_columns(engine, "task"))
    engine.dispose()


def test_the_blockers_migration_adds_and_drops_the_table(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0052")
    assert "taskblocker" not in inspect(engine).get_table_names()

    _migrate(engine, "0053")
    assert "taskblocker" in inspect(engine).get_table_names()

    _migrate(engine, "0052", down=True)
    assert "taskblocker" not in inspect(engine).get_table_names()
    engine.dispose()


def test_the_open_child_tasks_migration_moves_child_tasks_out_of_next(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0053")
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into project (id, name, working_dir, github_repo, archived, "
                "parallel_sessions, last_synced_at, created_at, updated_at) "
                "values (1, 'mine', :dir, null, 0, 0, null, '2026-01-01', '2026-01-01')"
            ),
            {"dir": str(tmp_path)},
        )
        for title, column, parent in (
            ("spec", "next", None),
            ("ticket in next", "next", 1),
            ("ticket in now", "now", 1),
            ("ticket in later", "later", 1),
            ("lone task in next", "next", None),
        ):
            conn.execute(
                text(
                    'insert into task (project_id, title, "column", position, parent_id, '
                    "created_at, updated_at) values (1, :title, :column, 0, :parent, "
                    "'2026-01-01', '2026-01-01')"
                ),
                {"title": title, "column": column, "parent": parent},
            )

    _migrate(engine, "0054")

    with engine.connect() as conn:
        columns = dict(conn.execute(text('select title, "column" from task')).all())
    assert columns == {
        "spec": "next",
        "ticket in next": "later",
        "ticket in now": "now",
        "ticket in later": "later",
        "lone task in next": "next",
    }
    engine.dispose()


def test_the_copied_links_migration_leaves_existing_tasks_unread_and_downgrades(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0054")
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into project (id, name, working_dir, github_repo, archived, "
                "parallel_sessions, last_synced_at, created_at, updated_at) "
                "values (1, 'mine', :dir, 'o/r', 0, 0, null, '2026-01-01', '2026-01-01')"
            ),
            {"dir": str(tmp_path)},
        )
        conn.execute(
            text(
                'insert into task (project_id, title, "column", position, issue_number, '
                "created_at, updated_at) values (1, 't', 'later', 0, 5, '2026-01-01', '2026-01-01')"
            )
        )

    _migrate(engine, "0055")

    with engine.connect() as conn:
        flags = conn.execute(
            text("select links_read, parent_touched, blockers_touched from task")
        ).one()
    assert tuple(flags) == (0, 0, 0)
    assert "pendinglink" in inspect(engine).get_table_names()

    _migrate(engine, "0054", down=True)
    assert "pendinglink" not in inspect(engine).get_table_names()
    assert "links_read" not in _columns(engine, "task")
    engine.dispose()


def test_the_created_tasks_migration_adds_and_drops_the_table(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0059")
    assert "createdtask" not in inspect(engine).get_table_names()

    _migrate(engine, "0060")
    assert "createdtask" in inspect(engine).get_table_names()

    _migrate(engine, "0059", down=True)
    assert "createdtask" not in inspect(engine).get_table_names()
    engine.dispose()


def test_the_finding_task_migration_adds_and_drops_the_table(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0086")
    assert "findingtask" not in inspect(engine).get_table_names()

    _migrate(engine, "0087")
    assert "findingtask" in inspect(engine).get_table_names()

    _migrate(engine, "0086", down=True)
    assert "findingtask" not in inspect(engine).get_table_names()
    engine.dispose()


def test_the_run_blockers_migration_keeps_the_one_blocker_a_run_had_as_its_first(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0060")
    assert "runblocker" not in inspect(engine).get_table_names()
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into run (id, task_id, workflow_id, workflow_name, workflow, state, "
                "task_title, blocked_by_run_id, created_at) values "
                "(7, 1, 'w', 'w', '{}', 'queued', 't', 5, '2026-01-01'), "
                "(8, 2, 'w', 'w', '{}', 'queued', 't', NULL, '2026-01-01')"
            )
        )

    _migrate(engine, "0061")

    with engine.connect() as conn:
        rows = conn.execute(
            text("select run_id, blocked_by_run_id, position from runblocker")
        ).all()
    assert [tuple(r) for r in rows] == [(7, 5, 0)]

    _migrate(engine, "0060", down=True)
    assert "runblocker" not in inspect(engine).get_table_names()
    engine.dispose()


def test_the_trigger_migration_drops_the_label_copies_and_pending_firings_and_keeps_numbers(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0062")
    assert "issue_labels" in _columns(engine, "task")
    with engine.begin() as conn:
        _insert(conn, "project", id=1, name="p", working_dir="/x")
        _insert(
            conn,
            "task",
            id=5,
            project_id=1,
            title="t",
            issue_number=3,
            issue_labels='["bug"]',
            labels_copied=0,
        )
        _insert(conn, "ownlabel", project_id=1, issue_number=3, label="bug")
        _insert(
            conn,
            "triggerfiring",
            project_id=1,
            task_id=5,
            issue_number=3,
            label="bug",
            workflow_id="w",
            title="t",
            body="",
        )

    _migrate(engine, "0063")

    tables = inspect(engine).get_table_names()
    assert "ownlabel" not in tables
    assert "issue_labels" not in _columns(engine, "task")
    with engine.connect() as conn:
        assert conn.execute(text("select count(*) from triggerfiring")).scalar() == 0
        assert conn.execute(text("select count(*) from task")).scalar() == 1
        sql = conn.execute(text("select sql from sqlite_master where name = 'task'")).scalar()
    assert "AUTOINCREMENT" in sql.upper()
    with engine.begin() as conn:  # a firing on a Local Task has no Issue number
        _insert(
            conn,
            "triggerfiring",
            project_id=1,
            task_id=5,
            issue_number=None,
            label="bug",
            workflow_id="w",
            title="t",
            body="",
        )
        _insert(conn, "task", project_id=1, title="new")
        conn.execute(text("delete from task where id = 6"))
        _insert(conn, "task", project_id=1, title="newer")
        assert conn.execute(text("select max(id) from task")).scalar() == 7  # 6 not reused

    _migrate(engine, "0062", down=True)
    assert "ownlabel" in inspect(engine).get_table_names()
    assert "issue_labels" in _columns(engine, "task")
    engine.dispose()


def test_the_run_children_migration_adds_and_drops_the_projects_last_choice(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0061")
    columns = {c["name"] for c in inspect(engine).get_columns("project")}
    assert "run_children_workflow" not in columns

    _migrate(engine, "0062")
    columns = {c["name"] for c in inspect(engine).get_columns("project")}
    assert "run_children_workflow" in columns

    _migrate(engine, "0061", down=True)
    columns = {c["name"] for c in inspect(engine).get_columns("project")}
    assert "run_children_workflow" not in columns
    engine.dispose()


def test_the_merge_record_migration_counts_every_task_in_done_as_put_there_by_you(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0063")
    with engine.begin() as conn:
        _insert(conn, "project", id=1, name="p", working_dir="/x")
        _insert(conn, "task", id=1, project_id=1, title="done", column="done")
        _insert(conn, "task", id=2, project_id=1, title="later", column="later")

    _migrate(engine, "0064")

    with engine.connect() as conn:
        rows = conn.execute(
            text("select id, done_by_user, branch_in_default from task order by id")
        ).all()
    assert [tuple(r) for r in rows] == [(1, 1, 0), (2, 0, 0)]
    assert {"merged_pull_request_at", "merge_commit"} <= set(_columns(engine, "task"))

    _migrate(engine, "0063", down=True)
    assert not {"done_by_user", "branch_in_default", "merge_commit"} & set(_columns(engine, "task"))
    engine.dispose()


def test_the_merge_step_migration_leaves_every_project_unable_to_merge_without_you(
    tmp_path: Path,
) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0066")
    with engine.begin() as conn:
        _insert(conn, "project", id=1, name="p", working_dir="/x")

    _migrate(engine, "0067")

    with engine.connect() as conn:
        assert conn.execute(text("select merge_without_you from project")).scalar() == 0
    assert {"end_commit", "skip_reason", "finish_owed"} <= set(_columns(engine, "step"))

    _migrate(engine, "0066", down=True)
    assert "merge_without_you" not in set(_columns(engine, "project"))
    assert "finish_owed" not in set(_columns(engine, "step"))
    engine.dispose()


def test_the_wait_for_checks_migration_leaves_every_project_waiting(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0067")
    with engine.begin() as conn:
        _insert(conn, "project", id=1, name="p", working_dir="/x")

    _migrate(engine, "0068")

    with engine.connect() as conn:
        assert conn.execute(text("select wait_for_checks from project")).scalar() == 1
    assert {"checks_wait_started_at", "checks_looked_at", "checks_seen"} <= set(
        _columns(engine, "step")
    )

    _migrate(engine, "0067", down=True)
    assert "wait_for_checks" not in set(_columns(engine, "project"))
    assert "checks_seen" not in set(_columns(engine, "step"))
    engine.dispose()


def test_the_areas_migration_upgrades_and_downgrades(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'cdeck.db'}")
    _migrate(engine, "0075")
    assert "areas" not in _columns(engine, "project")
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into project (name, working_dir, archived, parallel_sessions, "
                "merge_method, merge_without_you, wait_for_checks, created_at, updated_at) "
                "values ('p', '/x', 0, 0, 'merge', 0, 1, '2026-01-01', '2026-01-01')"
            )
        )

    _migrate(engine, "0076")
    with engine.connect() as conn:
        assert conn.execute(text("select areas from project")).scalar_one() == "[]"

    _migrate(engine, "0075", down=True)
    assert "areas" not in _columns(engine, "project")


def test_the_assessments_migration_moves_tracks_and_picks_over_so_that_every_task_routes_as_before(
    tmp_path: Path,
) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    engine = make_engine(url)
    _migrate(engine, "0076")
    added = [  # two Tracks added in Settings, one in the size order and one apart from it
        {"name": "research", "description": "Find things out.", "in_order": True},
        {"name": "design", "description": "Interface design.", "in_order": False},
    ]
    tracks_setting = [
        {"name": "trivial", "description": None, "in_order": True},
        {"name": "research", "description": "Find things out.", "in_order": True},
        {"name": "small", "description": None, "in_order": True},
        {"name": "large", "description": None, "in_order": True},
        {"name": "design", "description": added[1]["description"], "in_order": False},
        {"name": "human", "description": "Mine to do.", "in_order": False},
    ]
    on_track = {  # a Task on each Track, by title, and one untriaged
        "t-trivial": "trivial",
        "t-small": "small",
        "t-large": "large",
        "t-human": "human",
        "t-research": "research",
        "t-design": "design",
        "t-none": None,
    }
    with engine.begin() as conn:
        conn.execute(
            text("insert into appsetting (key, value) values ('tracks', :v)"),
            {"v": json.dumps(tracks_setting)},
        )
        _insert(
            conn,
            "project",
            id=1,
            name="p",
            working_dir="/x",
            triage_workflow="triage",
            trivial_workflow="trivial",
            small_workflow="",
            large_workflow="breakdown",
            added_track_workflows=json.dumps({"research": "research-flow"}),
        )
        # `design` has no pick, so a Task on it would block: it keeps a rule that blocks as before.
        for title, track in on_track.items():
            _insert(
                conn,
                "task",
                project_id=1,
                title=title,
                track=track,
                track_source="override" if track == "small" else "triage" if track else None,
                track_reason="why" if track else None,
            )
        _insert(
            conn,
            "run",
            task_id=1,
            workflow_id="w",
            workflow_name="w",
            workflow='{"steps": []}',
            state="completed",
            track="trivial",
        )
        _insert(
            conn,
            "run",
            task_id=5,
            workflow_id="w",
            workflow_name="w",
            workflow='{"steps": []}',
            state="completed",
            track="research",
        )
        _insert(
            conn,
            "run",
            task_id=7,
            workflow_id="w",
            workflow_name="w",
            workflow='{"steps": []}',
            state="completed",
            track=None,
        )

    _migrate(engine, "0077")
    engine.dispose()

    with TestClient(
        create_app(Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost())
    ) as client:
        by_title = {t["title"]: t for t in client.get("/api/projects/1/tasks").json()}
        for title, track in on_track.items():
            assert by_title[title]["track"] == track, title  # every Task routes as before
        assert (by_title["t-large"]["kind"], by_title["t-large"]["effort"]) == (
            "technical",
            "large",
        )
        assert (by_title["t-human"]["kind"], by_title["t-human"]["effort"]) == ("human", "small")
        assert (by_title["t-research"]["kind"], by_title["t-research"]["effort"]) == (
            "research",
            "small",
        )
        assert by_title["t-none"]["kind"] is None
        assert by_title["t-small"]["assessment_source"] == "you"
        assert by_title["t-trivial"]["assessment_reason"] == "why"

        [listed] = client.get("/api/projects").json()
        kinds = {k["name"]: k["description"] for k in listed["kinds"]}
        assert list(kinds) == ["technical", "human", "research", "design"]
        assert kinds["design"] == "Interface design."
        assert kinds["human"] == "Mine to do."

        [project] = client.get("/api/projects").json()
        assert [
            (r["name"], r["workflow"], r["kinds"], r["efforts"]) for r in project["tracks"]
        ] == [
            ("human", "human", ["human"], None),
            ("research", "research-flow", ["research"], None),
            ("design", "", ["design"], None),
            ("trivial", "trivial", None, ["trivial"]),
            ("small", "", None, ["small"]),
            ("large", "breakdown", None, ["large"]),
            ("default", "human", None, None),
        ]
        assert project["triage_workflow"] == "triage"
        assert "trivial_workflow" not in project

        runs = {
            r["task_id"]: r
            for task_id in (1, 5, 7)
            for r in client.get(f"/api/tasks/{task_id}/runs").json()
        }
        assert (runs[1]["track"], runs[1]["track_place"]) == ("trivial", 3)
        assert runs[1]["assessment"] == {"kind": "technical", "effort": "trivial", "areas": []}
        assert (runs[5]["track"], runs[5]["track_place"]) == ("research", 1)
        assert (runs[7]["track"], runs[7]["assessment"]) == (None, None)

    engine = make_engine(url)
    with engine.connect() as conn:
        assert (
            conn.execute(text("select count(*) from appsetting where key = 'tracks'")).scalar() == 0
        )
    assert "track" not in _columns(engine, "task")

    _migrate(engine, "0076", down=True)
    with engine.connect() as conn:
        tasks = dict(conn.execute(text("select title, track from task")).all())
        project = conn.execute(
            text("select trivial_workflow, large_workflow, added_track_workflows from project")
        ).one()
    assert tasks == on_track
    assert (project[0], project[1], json.loads(project[2])) == (
        "trivial",
        "breakdown",
        {"research": "research-flow"},
    )
    assert {"kind", "effort", "assessment_source"}.isdisjoint(_columns(engine, "task"))
    engine.dispose()


def test_an_added_track_named_like_a_built_in_kind_or_the_catch_all_keeps_its_own_kind_and_rule(
    tmp_path: Path,
) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    engine = make_engine(url)
    _migrate(engine, "0076")
    tracks_setting = [
        {"name": "trivial", "description": None, "in_order": True},
        {"name": "small", "description": None, "in_order": True},
        {"name": "large", "description": None, "in_order": True},
        {"name": "technical", "description": "Deep tech.", "in_order": False},
        {"name": "default", "description": "A default of mine.", "in_order": False},
        {"name": "human", "description": None, "in_order": False},
    ]
    on_track = ["trivial", "small", "large", "human", "technical", "default"]
    with engine.begin() as conn:
        conn.execute(
            text("insert into appsetting (key, value) values ('tracks', :v)"),
            {"v": json.dumps(tracks_setting)},
        )
        _insert(
            conn,
            "project",
            id=1,
            name="p",
            working_dir="/x",
            trivial_workflow="trivial",
            small_workflow="small",
            large_workflow="large",
            added_track_workflows=json.dumps({"technical": "tech-flow"}),
        )
        for track in on_track:
            _insert(conn, "task", project_id=1, title=track, track=track)
        for task_id, track in ((5, "technical"), (6, "default")):
            _insert(
                conn,
                "run",
                task_id=task_id,
                workflow_id="w",
                workflow_name="w",
                workflow='{"steps": []}',
                state="completed",
                track=track,
            )
    _migrate(engine, "0077")
    engine.dispose()

    with TestClient(
        create_app(Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost())
    ) as client:
        by_title = {t["title"]: t for t in client.get("/api/projects/1/tasks").json()}
        for track in on_track:  # every Task routes to the Track it had, or its renamed form
            expected = f"{track}-track" if track in ("technical", "default") else track
            assert by_title[track]["track"] == expected, track
        assert by_title["small"]["effort"] == "small"  # still by Effort, not by the Kind pick
        assert (by_title["technical"]["kind"], by_title["technical"]["effort"]) == (
            "technical-track",
            "small",
        )

        [listed] = client.get("/api/projects").json()
        kinds = {k["name"]: k["description"] for k in listed["kinds"]}
        assert list(kinds) == ["technical", "human", "technical-track", "default-track"]
        assert kinds["technical-track"] == "Deep tech."
        assert kinds["default-track"] == "A default of mine."
        assert kinds["technical"] != "Deep tech."

        [project] = client.get("/api/projects").json()
        assert [(r["name"], r["workflow"], r["kinds"]) for r in project["tracks"]] == [
            ("human", "human", ["human"]),
            ("technical-track", "tech-flow", ["technical-track"]),
            ("default-track", "", ["default-track"]),
            ("trivial", "trivial", None),
            ("small", "small", None),
            ("large", "large", None),
            ("default", "human", None),
        ]
        runs = {task_id: client.get(f"/api/tasks/{task_id}/runs").json()[0] for task_id in (5, 6)}
        assert runs[5]["track_place"] == 1  # looked up under the renamed Track
        assert runs[6]["track_place"] == 2
    engine.dispose()


def _database_before_project_kinds(engine: Engine, setting: list[dict] | None) -> None:
    """Revision 0080 with a Project, an archived one, triaged Tasks on added Kinds, and the Kinds
    setting, if any.
    """
    _migrate(engine, "0080")
    with engine.begin() as conn:
        conn.execute(text("delete from appsetting where key = 'kinds'"))  # 0077 seeds one
        if setting is not None:
            conn.execute(
                text("insert into appsetting (key, value) values ('kinds', :v)"),
                {"v": json.dumps(setting)},
            )
        tracks = [
            {"name": "human", "workflow": "human", "kinds": ["human"]},
            {"name": "looks", "workflow": "design-flow", "kinds": ["design"]},
            {"name": "default", "workflow": "human"},
        ]
        for number, archived in ((1, False), (2, True)):
            _insert(
                conn,
                "project",
                id=number,
                name=f"p{number}",
                working_dir="/x",
                archived=archived,
                tracks=json.dumps(tracks if setting else [tracks[0], tracks[2]]),
            )
        for task_id, project_id, kind in (
            (1, 1, "design" if setting else "technical"),
            (2, 1, "human"),
            (3, 2, "research" if setting else "technical"),
        ):
            _insert(conn, "task", id=task_id, project_id=project_id, kind=kind, effort="small")


def _tasks_of(client: TestClient) -> dict[int, tuple]:
    found = [t for p in (1, 2) for t in client.get(f"/api/projects/{p}/tasks").json()]
    return {t["id"]: (t["kind"], t["effort"], t["areas"], t["track"]) for t in found}


def test_every_project_gets_a_copy_of_the_kinds_and_no_task_changes(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    engine = make_engine(url)
    setting = [
        {"name": "technical", "description": None},
        {"name": "human", "description": "Mine to do."},
        {"name": "research", "description": "Reading."},
        {"name": "design", "description": "Looks."},
    ]
    _database_before_project_kinds(engine, setting)

    _migrate(engine, "0081")
    with engine.connect() as conn:
        stored = [json.loads(k) for (k,) in conn.execute(text("select kinds from project"))]
        settings = conn.execute(text("select count(*) from appsetting where key = 'kinds'"))
        assert settings.scalar() == 0
    assert stored == [setting, setting]  # in order, the shipped description still left out
    engine.dispose()

    with TestClient(
        create_app(Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost())
    ) as client:
        projects = [
            *client.get("/api/projects").json(),
            *client.get("/api/projects", params={"archived": True}).json(),
        ]
        for project in projects:
            assert [k["name"] for k in project["kinds"]] == [k["name"] for k in setting]
            assert project["kinds"][1]["description"] == "Mine to do."
        # An archived Project's Tasks are read once it is back, which changes none of them.
        assert client.post("/api/projects/2/unarchive").is_success
        assert _tasks_of(client) == {
            1: ("design", "small", [], "looks"),
            2: ("human", "small", [], "human"),
            3: ("research", "small", [], "default"),
        }

    engine = make_engine(url)
    with engine.begin() as conn:  # the Projects go their own ways before going back
        conn.execute(
            text("update project set kinds = :v where id = 2"),
            {
                "v": json.dumps(
                    [
                        {"name": "technical", "description": "Theirs."},
                        {"name": "design", "description": "Theirs."},
                        {"name": "sales", "description": "Selling."},
                    ]
                )
            },
        )
    _migrate(engine, "0080", down=True)
    with engine.connect() as conn:
        value = conn.execute(text("select value from appsetting where key = 'kinds'")).scalar()
    assert json.loads(value) == [*setting, {"name": "sales", "description": "Selling."}]
    assert "kinds" not in _columns(engine, "project")
    engine.dispose()


def test_without_the_kinds_setting_the_projects_have_the_built_in_ones(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    engine = make_engine(url)
    _database_before_project_kinds(engine, None)

    _migrate(engine, "0081")
    with engine.connect() as conn:
        assert [k for (k,) in conn.execute(text("select kinds from project"))] == ["[]", "[]"]
    engine.dispose()
    with TestClient(
        create_app(Settings(database_url=url), github=FakeGitHub(), session_host=FakeSessionHost())
    ) as client:
        [project] = client.get("/api/projects").json()
        assert [k["name"] for k in project["kinds"]] == ["technical", "human"]

    engine = make_engine(url)
    _migrate(engine, "0080", down=True)
    with engine.connect() as conn:
        found = conn.execute(text("select count(*) from appsetting where key = 'kinds'"))
        assert found.scalar() == 0
    engine.dispose()


def test_the_migration_takes_on_every_task_there_is_and_moves_none(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    _step_1_database(url, tmp_path)
    engine = make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0090")
        conn.execute(text("""update task set "column" = 'done' where title = 'second'"""))
    query = text('select title, "column", position from task order by id')
    with engine.connect() as conn:
        before = conn.execute(query).all()
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")

    with engine.connect() as conn:
        assert conn.execute(query).all() == before
        rows = conn.execute(text("select taken_on_at, created_at from task")).all()
    assert [row[0] for row in rows] == [row[1] for row in rows]
    engine.dispose()


def test_an_issue_reopened_after_the_migration_goes_to_later(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    _step_1_database(url, tmp_path)
    engine = make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0090")
        conn.execute(text("update project set github_repo = 'o/r'"))
        conn.execute(
            text(
                """update task set "column" = 'done', issue_number = 7, """
                "issue_state = 'closed' where title = 'second'"
            )
        )
    engine.dispose()
    github = FakeGitHub()
    github.open_issue("o/r", 7, "second")
    app = create_app(Settings(database_url=url), github=github, session_host=FakeSessionHost())
    with TestClient(app) as client:
        [project] = client.get("/api/projects").json()

        response = client.post(f"/api/projects/{project['id']}/sync")

        assert response.status_code == 200, response.text
        later = client.get(f"/api/projects/{project['id']}/board").json()["later"]
        assert 7 in [task["issue_number"] for task in later]


def test_the_note_category_migration_marks_only_what_cdeck_can_tell(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"
    engine = make_engine(url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    handoff = "# Continuation Note\n\nGo on."
    rows = [
        # id, task, author, text, day
        (1, 1, "agent", handoff, 1),
        (2, 1, "agent", handoff, 3),  # the newest of Task 1, though not the last made
        (3, 1, "agent", handoff, 2),
        (4, 2, "agent", "  " + handoff + "\n", 1),  # the only one of Task 2
        (5, 1, "user", handoff, 4),
        (6, 1, "agent", "# Continuation Note", 4),  # a heading with nothing below it
        (7, 1, "cdeck", "Answered before this Task moved from small to large. Treat.", 1),
        (8, 1, "cdeck", "Answered while this Task was triaged as small. Treat.", 2),
        (9, 1, "agent", "Answered while this Task was triaged as small. Treat.", 2),
        (10, 1, "cdeck", "Merged anyway at abc, though the Run was not ready to merge.", 2),
        (11, 1, "agent", "# Spec\n\nBuild it.", 2),
    ]
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0094")
        for note_id, task_id, author, body, day in rows:
            conn.execute(
                text(
                    "insert into note (id, task_id, author, text, created_at) "
                    "values (:id, :task, :author, :text, :at)"
                ),
                {"id": note_id, "task": task_id, "author": author, "text": body,
                 "at": f"2026-01-0{day} 00:00:00.000000"},
            )  # fmt: skip
        command.upgrade(config, "head")
        found = conn.execute(
            text(
                "select id, category, superseded_by_note_id, superseded_marked_by, "
                "superseded_at is not null from note order by id"
            )
        ).all()
    engine.dispose()

    plain = (None, None, None, 0)
    assert {row[0]: tuple(row[1:]) for row in found} == {
        1: ("continuation", 2, "cdeck", 1),
        2: ("continuation", None, None, 0),
        3: ("continuation", 2, "cdeck", 1),
        4: ("continuation", None, None, 0),
        5: plain,
        6: plain,
        7: ("carry-over", None, None, 0),
        8: ("carry-over", None, None, 0),
        9: plain,
        10: plain,
        11: plain,
    }
