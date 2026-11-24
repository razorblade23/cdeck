from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import Engine, inspect, text

from cdeck.config import Settings
from cdeck.main import create_app

TABLES = {"project", "task", "idea"}


def _version(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return [row[0] for row in conn.execute(text("select version_num from alembic_version"))]


def test_startup_migrates_empty_in_memory_database(client: TestClient) -> None:
    engine = client.app.state.engine
    assert set(inspect(engine).get_table_names()) >= TABLES
    assert _version(engine) == ["0001"]


def test_startup_creates_schema_in_empty_database_file(tmp_path: Path) -> None:
    db_file = tmp_path / "cdeck.db"
    assert not db_file.exists()

    with TestClient(create_app(Settings(database_url=f"sqlite:///{db_file}"))) as client:
        assert set(inspect(client.app.state.engine).get_table_names()) >= TABLES


def test_restarting_against_up_to_date_database_changes_nothing(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'cdeck.db'}"

    with TestClient(create_app(Settings(database_url=url))) as first:
        with first.app.state.engine.begin() as conn:
            conn.execute(
                text(
                    "insert into project (name, working_dir, archived, created_at, updated_at) "
                    "values ('p', '/tmp', 0, '2026-01-01', '2026-01-01')"
                )
            )
        before = _version(first.app.state.engine)

    with TestClient(create_app(Settings(database_url=url))) as second:
        engine = second.app.state.engine
        assert _version(engine) == before
        with engine.connect() as conn:
            assert conn.execute(text("select count(*) from project")).scalar() == 1
