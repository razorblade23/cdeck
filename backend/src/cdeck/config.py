from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, read from environment variables prefixed with CDECK_ (or a .env file)."""

    model_config = SettingsConfigDict(env_prefix="CDECK_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8420
    # Host names cdeck answers for besides localhost, 127.0.0.1 and ::1, separated by commas.
    allowed_hosts: str = ""
    database_url: str = "sqlite:///./cdeck.db"
    # Built frontend served at "/" in production. Ignored if the directory does not exist.
    frontend_dist: Path = Path(__file__).resolve().parents[3] / "frontend" / "dist"
    # Whether the database is backed up once a day, keeping the newest 14. Needs a database file.
    backup_enabled: bool = True
    # The folder the backups go in. Unset, it is `backups` beside the database file.
    backup_dir: Path | None = None
    # The timer that syncs every Project with a repo at startup and then on this interval.
    sync_timer_enabled: bool = True
    sync_interval_seconds: float = Field(default=300, gt=0, le=86400, allow_inf_nan=False)
    # The watch that notices changes in the Session host, such as a Session ending, stores the
    # conversations Sessions report, removes the Worktrees of Done Tasks whose Sessions ended and
    # has open pages told of changes. It waits this long between two looks.
    session_watch_enabled: bool = True
    session_watch_interval_seconds: float = Field(default=1, gt=0, le=3600, allow_inf_nan=False)
    # How long a Session must have been Needs input or Ready before a Notification says so. The
    # watch sends them, so there are none with it turned off.
    notification_delay_seconds: float = Field(default=10, gt=0, le=3600, allow_inf_nan=False)
    # The look at the Runs, which carries each on once its Agent step has ended, or finds it was
    # interrupted. It waits this long between two looks.
    run_observer_enabled: bool = True
    run_observer_interval_seconds: float = Field(default=1, gt=0, le=3600, allow_inf_nan=False)
    # How many Tasks Now may hold at once, across all Projects. Its heading turns amber above one
    # fewer, never below 1.
    wip_limit: int = Field(default=2, ge=1)
    # How many Agent steps that change files may run at once in each Project (Sessions don't
    # count, ADR-0012). The others wait Queued.
    agent_step_limit: int = Field(default=1, ge=1)
    # How many read-only steps (Agent steps that don't change files, Model steps on Claude) may
    # run at once in each Project, besides those (ADR-0035).
    read_only_step_limit: int = Field(default=3, ge=1)
    # How many steps of both kinds may run at once across all Projects together. Off unless set.
    agent_step_ceiling: int | None = Field(default=None, ge=1)
    # Holds an Agent step Queued while either Plan limit is at or above this percent (ADR-0017).
    # Off unless set.
    plan_hold_percent: int | None = Field(default=None, ge=1, le=100)
    # Extra arguments for the `claude` of every Session, split as a shell would split them.
    claude_args: str = ""
    # Extra arguments for the `codex` of every Codex Session, split as a shell would split them.
    codex_args: str = ""
    # Whether the last exchange of an ended Session is condensed into its Task's Handoff note, by
    # a model call, and which model that uses. Without it the note stays an excerpt of the reply.
    handoff_summary: bool = True
    handoff_model: str = "haiku"
    # The model that call uses for a Codex Session's exchange, as `codex -m` takes it: each Agent
    # condenses its own Sessions' exchanges with a model of its own.
    codex_handoff_model: str = "gpt-6-luna"

    @property
    def local_url(self) -> str:
        """Where a Session on this machine reaches cdeck."""
        host = "127.0.0.1" if self.host in ("0.0.0.0", "::", "") else self.host
        return f"http://[{host}]:{self.port}" if ":" in host else f"http://{host}:{self.port}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
