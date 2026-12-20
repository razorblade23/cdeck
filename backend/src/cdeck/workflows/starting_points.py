"""The Starting points cdeck ships (ADR-0060): the reference Workflow files, each a copy of the
file of the same name in `docs/workflows/`, with what it says it does and what it needs. Both
are worked out from the file, never written down a second time.
"""

from dataclasses import dataclass
from pathlib import Path

import yaml

from cdeck.workflows import files
from cdeck.workflows.occupancy import changes_files

TEMPLATES = Path(__file__).parent / "templates"

# In the order they are offered.
IDS = ("triage", "triage-local", "trivial", "small", "implement", "breakdown")


@dataclass(frozen=True)
class Needs:
    skills: tuple[str, ...]  # the skills its Steps name, in order of first use
    grants: tuple[str, ...]  # the Grants the file defines
    # Whether a Step changes files or delegates, so the Project needs Parallel Sessions.
    parallel_sessions: bool


@dataclass(frozen=True)
class StartingPoint:
    id: str
    description: str
    needs: Needs


def listed() -> list[StartingPoint]:
    return [_read(starting_point_id) for starting_point_id in IDS]


def _read(starting_point_id: str) -> StartingPoint:
    text = (TEMPLATES / f"{starting_point_id}.yaml").read_text(encoding="utf-8")
    document = yaml.safe_load(text)
    steps = list(files.walk(document["steps"]))
    return StartingPoint(
        id=starting_point_id,
        description=" ".join(str(document["description"]).split()),
        needs=Needs(
            skills=tuple(dict.fromkeys(s["skill"] for s in steps if "skill" in s)),
            grants=tuple(document.get("grants", {})),
            parallel_sessions=any(s["type"] == "delegate" or changes_files(s) for s in steps),
        ),
    )
