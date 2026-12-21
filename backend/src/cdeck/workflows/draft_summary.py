"""What a Workflow Draft changes in the file as it is now (ADR-0060): the Steps it adds, removes
and changes, by id, and the change in `projects:`. A new file has no Steps yet, so every one is
added. It says too what the Draft widens (Grants, MCP servers and Triggers, as the save
confirmation words it) and whether it is stale: the file is not as it was when the Draft was
written.
"""

from dataclasses import dataclass
from typing import Any

from cdeck.workflows import files


@dataclass(frozen=True)
class DraftSummary:
    steps_added: list[str]
    steps_removed: list[str]
    steps_changed: list[str]
    projects_added: list[str]
    projects_removed: list[str]
    widens: list[str]
    stale: bool


def summarise(
    draft_text: str,
    current_text: str | None,
    *,
    widens: list[str],
    stale: bool,
) -> DraftSummary:
    """The Draft's text compared with the file's text now (None where the file is not there).
    `widens` and `stale` are worked out by the caller, which has the file's version and the
    save confirmation's code to hand.
    """
    drafted = _steps_by_id(draft_text)
    current = {} if current_text is None else _steps_by_id(current_text)
    drafted_projects = _projects(draft_text)
    current_projects = [] if current_text is None else _projects(current_text)
    return DraftSummary(
        steps_added=[i for i in drafted if i not in current],
        steps_removed=[i for i in current if i not in drafted],
        steps_changed=[i for i in drafted if i in current and drafted[i] != current[i]],
        projects_added=[p for p in drafted_projects if p not in current_projects],
        projects_removed=[p for p in current_projects if p not in drafted_projects],
        widens=widens,
        stale=stale,
    )


def _document(text: str) -> dict[str, Any]:
    document, problem = files.load(text)
    return document if problem is None and isinstance(document, dict) else {}


def _projects(text: str) -> list[str]:
    projects = _document(text).get("projects")
    if not isinstance(projects, list):
        return []
    return list(dict.fromkeys(p for p in projects if isinstance(p, str)))


def _steps_by_id(text: str) -> dict[str, Any]:
    """Every Step of the file by id, those inside a Condition's branches too. It does not rely on
    the file being valid, as the file now on disk may not be.
    """
    found: dict[str, Any] = {}
    _collect(_document(text).get("steps"), found)
    return found


def _collect(steps: Any, found: dict[str, Any]) -> None:
    if not isinstance(steps, list):
        return
    for step in steps:
        if not isinstance(step, dict):
            continue
        if isinstance(step.get("id"), str):
            found.setdefault(step["id"], _without_inner_steps(step))
        cases = step.get("cases")
        for branch in cases.values() if isinstance(cases, dict) else ():
            _collect(branch, found)
        _collect(step.get("otherwise"), found)
        _collect(step.get("steps"), found)


def _without_inner_steps(step: dict) -> dict:
    """The Step as it stands alone: a Condition's branches name the ids of their Steps, which are
    compared on their own, so a change to one inside is not a change to the Condition.
    """

    def ids(branch: Any) -> Any:
        if not isinstance(branch, list):
            return branch
        return [s.get("id") if isinstance(s, dict) else s for s in branch]

    alone = dict(step)
    if isinstance(step.get("cases"), dict):
        alone["cases"] = {label: ids(branch) for label, branch in step["cases"].items()}
    if "otherwise" in step:
        alone["otherwise"] = ids(step["otherwise"])
    if "steps" in step:
        alone["steps"] = ids(step["steps"])
    return alone
