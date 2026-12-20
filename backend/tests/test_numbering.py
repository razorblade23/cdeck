"""The numbers of migrations and ADRs, which branches in progress at once can both take."""

import re
from collections import Counter
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from cdeck.db import MIGRATIONS_DIR

# Written out on purpose. Two branches that each add a migration 0069 have no file in common, so
# git would merge both without a word. Each changes this line too, so the second one conflicts
# here. Then renumber yours and its `down_revision` (docs/agents/parallel-work.md).
LATEST_MIGRATION = "0078"

ADR_DIR = Path(__file__).resolve().parents[2] / "docs" / "adr"


def _taken_twice(files: list[Path]) -> list[str]:
    numbers = Counter(file.name[:4] for file in files)
    return sorted(number for number, count in numbers.items() if count > 1)


def test_the_migrations_are_one_chain_that_ends_at_the_latest() -> None:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    assert ScriptDirectory.from_config(config).get_heads() == [LATEST_MIGRATION]


def test_each_migration_has_a_number_of_its_own_and_is_named_by_it() -> None:
    files = sorted((MIGRATIONS_DIR / "versions").glob("[0-9]*.py"))
    assert files
    assert _taken_twice(files) == []
    for file in files:
        revision = re.search(r'^revision\b[^=]*= "(.+)"', file.read_text(), re.MULTILINE)
        assert revision and revision[1] == file.name[:4], file.name


def test_each_adr_has_a_number_of_its_own() -> None:
    files = sorted(ADR_DIR.glob("[0-9]*.md"))
    assert files
    assert _taken_twice(files) == []
