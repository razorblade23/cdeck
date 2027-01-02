"""The Merge step's one front (ADR-0042, ADR-0048, ADR-0055): the Step kind `MERGE`, which `Runs`
finds in the registry (ADR-0056), what a look at the checks comes to (`deciding`, which a press of
Merge that waits asks too) and a round of fixing failed checks (`fixing`).

Outside code imports from this package and nothing under it; `tests/test_merge_step_imports.py`
checks it. The one reach past it is `conftest.py`'s monkeypatch of `deciding.NO_CHECK_AFTER`, a
string target.

It imports `deciding` and `finishing` (the owed finish, `finish_owed`), which build on the board,
git and the models, so that `run_lookup`, which `kind` and `fixing` build on, can import it.
`MERGE`, `stands` and `carry_on` are found when they are first asked for.
"""

from typing import TYPE_CHECKING, Any

from cdeck.workflows.merge_step.deciding import (
    GIVE_UP_AFTER,
    LOOK_EVERY,
    SKIP_TEXT,
    Failed,
    Fix,
    Go,
    Merged,
    Skipped,
    Stopped,
    Wait,
    Waiting,
    accepted_head,
    agent_definition,
    facts_of,
    failed_checks_message,
    judge,
    stored_output,
)
from cdeck.workflows.merge_step.finishing import finish_owed

if TYPE_CHECKING:
    from cdeck.workflows.merge_step.fixing import carry_on
    from cdeck.workflows.merge_step.kind import MERGE, stands

# Found where they are first asked for: `kind` and `fixing` import `run_context` and `run_lookup`,
# and `run_lookup` imports this package.
_LATER = {"MERGE": "kind", "stands": "kind", "carry_on": "fixing"}


def __getattr__(name: str) -> Any:
    if (part := _LATER.get(name)) is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    return getattr(import_module(f"{__name__}.{part}"), name)


__all__ = [
    "GIVE_UP_AFTER",
    "LOOK_EVERY",
    "MERGE",
    "SKIP_TEXT",
    "Failed",
    "Fix",
    "Go",
    "Merged",
    "Skipped",
    "Stopped",
    "Wait",
    "Waiting",
    "accepted_head",
    "agent_definition",
    "carry_on",
    "facts_of",
    "failed_checks_message",
    "finish_owed",
    "judge",
    "stands",
    "stored_output",
]
