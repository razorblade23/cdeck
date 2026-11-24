from collections.abc import Iterator

from sqlmodel import Session, SQLModel, create_engine

from cdeck.config import get_settings

engine = create_engine(
    get_settings().database_url,
    connect_args={"check_same_thread": False},
)


def init_db() -> None:
    # Import models here so their tables are registered before create_all.
    SQLModel.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
