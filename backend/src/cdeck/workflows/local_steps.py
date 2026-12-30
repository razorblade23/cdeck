"""What makes a Step or an Attempt local, and how a failed local Attempt is followed (ADR-0028).

A Model step is local where its definition names a Backend. Its Attempt is local where it ran on
one. A failed local Attempt may be followed by one on Claude, which is the fallback: that Step is
then carried out as a Model step on Claude, and keeps the note on why until the Attempt has it.
"""

from collections.abc import Mapping
from typing import Any

from cdeck.workflows import plan_limit_fallback
from cdeck.workflows.files import CLAUDE_CODE
from cdeck.workflows.keeping_model import keeps_model
from cdeck.workflows.models import Attempt, Run, Step

# The model of the fallback to Claude when neither Dispatch nor the Step chose one.
FALLBACK_MODEL = "haiku"
# The reasons a local Attempt fails for that it is followed by one on Claude.
FALLBACK_REASONS = (
    "backend_not_answering",
    "time_limit",
    "output_not_matching_schema",
    "prompt_too_long",
)


def names_backend(definition: Mapping[str, Any]) -> bool:
    """Whether the Step's definition has it run on a local Backend."""
    return "backend" in definition


def request_is_local(request: Mapping[str, Any]) -> bool:
    """Whether the request for an Attempt has it run on a local Backend."""
    return bool(request.get("backend"))


def ran_locally(attempt: Attempt) -> bool:
    """Whether the Attempt ran, or runs, on a local Backend."""
    return attempt.backend is not None


def any_ran_locally(attempts: list[Attempt]) -> bool:
    return any(ran_locally(attempt) for attempt in attempts)


def awaits_fallback(step: Step) -> bool:
    """Whether an Attempt of the Step was followed up and the fallback Attempt is yet to start: a
    failed local Attempt of a Model step, or one Stopped by Plan limit of an Agent step.
    """
    return step.fallback_note is not None


def carried_out_by(definition: dict[str, Any], step: Step) -> dict[str, Any]:
    """The definition a Step is carried out by: where its fallback is yet to start, the Model step
    on Claude, without its `backend`, or the Agent step with its `fallback`'s Agent.
    """
    if not awaits_fallback(step):
        return definition
    if plan_limit_fallback.KEY in definition:
        return plan_limit_fallback.carried_out_by(definition)
    return {key: value for key, value in definition.items() if key != "backend"}


def is_followed_by_fallback(attempt: Attempt) -> bool:
    """Whether the failed Attempt is followed by one on Claude. An Attempt on Claude, and so a
    failed fallback, never is.
    """
    return ran_locally(attempt) and attempt.reason in FALLBACK_REASONS


def fallback_model(run: Run, definition: Mapping[str, Any]) -> str:
    """The model of the fallback Attempt, not the Default model: the Dispatch choice, else the
    Step's, else the fallback model. A Dispatch choice of another Agent is not a Claude model,
    and none reaches a Step that keeps its own (`keep_model`).
    """
    dispatched = run.model if (run.model_agent or CLAUDE_CODE) == CLAUDE_CODE else None
    if keeps_model(definition):
        dispatched = None
    return dispatched or definition.get("model") or FALLBACK_MODEL


def fallback_note(attempt: Attempt, why: str) -> str:
    return f"The Attempt on {attempt.backend} failed: {why}"
