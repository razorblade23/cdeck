"""The second Agent of an Agent step with `fallback`, which makes one more Attempt of the step
when an Attempt of it is Stopped by Plan limit (ADR-0081).

That Attempt is carried out by the Step's definition with the fallback's Agent, model, Thinking
level and limits in place of the Step's own, and everything else as it is: its prompt and Grants
above all. Every other Attempt of the Step goes by the definition as the file has it.
"""

from collections.abc import Mapping
from typing import Any

from cdeck.workflows import files
from cdeck.workflows.models import Attempt, Run

KEY = "fallback"
# What belongs to the Step's own Agent, which the fallback gives its own of or leaves out.
_OWN = ("agent", "model", "thinking", "limits")


def carried_out_by(definition: Mapping[str, Any]) -> dict[str, Any]:
    """The definition the fallback Attempt is carried out by. A model chosen at Dispatch doesn't
    reach it (`keep_model`), and a `verify.model` is one of the Step's own Agent, so it goes.
    """
    carried = {k: v for k, v in definition.items() if k not in (KEY, *_OWN)}
    carried.update(definition[KEY])
    carried["keep_model"] = True
    if "verify" in carried:
        carried["verify"] = {k: v for k, v in carried["verify"].items() if k != "model"}
    return carried


def ran_on_fallback(run: Run, definition: Mapping[str, Any], attempt: Attempt) -> bool:
    """Whether the Attempt of this Step was made by its `fallback`, whose Agent is never the
    Step's own.
    """
    return KEY in definition and attempt.agent != files.agent_of(run.workflow, dict(definition))


def follows(run: Run, definition: Mapping[str, Any], attempt: Attempt) -> bool:
    """Whether the Attempt is to be followed by one of the `fallback`: only one that was Stopped
    by Plan limit, and never one the fallback made itself.
    """
    return (
        attempt.state == "stopped_by_plan_limit"
        and KEY in definition
        and not ran_on_fallback(run, definition, attempt)
    )


def note(attempt: Attempt, why: str) -> str:
    return f"The Attempt on {files.agent_name(attempt.agent)} failed: {why}"


def limits_to_carry(run: Run, definition: Mapping[str, Any], last: Attempt) -> dict[str, Any]:
    """The limits of the last Attempt that a Retry starts from. Those of the fallback are the
    second Agent's, and a Retry starts with the first again, so it starts from the file's.
    """
    return {} if ran_on_fallback(run, definition, last) else dict(last.limits)
