from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, read from environment variables prefixed with CDECK_ (or a .env file)."""

    model_config = SettingsConfigDict(env_prefix="CDECK_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8420
    database_url: str = "sqlite:///./cdeck.db"
    # Built frontend served at "/" in production. Ignored if the directory does not exist.
    frontend_dist: Path = Path(__file__).resolve().parents[3] / "frontend" / "dist"


@lru_cache
def get_settings() -> Settings:
    return Settings()
