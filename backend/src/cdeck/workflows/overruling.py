"""Your overruling of a review at a Gate (ADR-0075, ADR-0073). An answer of a Gate with
`findings: rejected` or `findings: deferred` does that to the open blocking findings, which the
Gate lists and which you may also mark one by one. Here are the file rule, what the Gate's output
keeps, and `laid_on`, which `findings.of_run` lays on a list. cdeck goes by your word: no model
reads your note.
"""

from collections.abc import Iterable, Mapping
from typing import Any

# What your Answer or your mark can do to a finding.
STATES = ("rejected", "deferred")
# The reason of a finding you overruled with no note.
NO_NOTE = "You overruled it at the Gate, without a note."


def of_answers(gate: Mapping[str, Any]) -> dict[str, str]:
    """What each Answer of a Gate does to the open blocking findings, for those that say."""
    return {
        a["answer"]: a["findings"]
        for a in gate.get("answers", [])
        if isinstance(a, dict) and "findings" in a
    }


def gates_in(workflow: dict[str, Any]) -> set[str]:
    """The ids of the Gates of a Workflow that have an answer with `findings`."""
    from cdeck.workflows import files  # here: it imports this module

    return {
        step["id"]
        for step in files.walk(workflow.get("steps", []))
        if step["type"] == "gate" and of_answers(step)
    }


def answered_after(workflow: dict[str, Any], steps: Iterable[Any], position: int) -> bool:
    """Whether you gave an Answer that has `findings` at a Gate recorded after `position`. `steps`
    are the Step records of the Run that count.
    """
    from cdeck.workflows import files  # here: it imports this module

    gates = {s["id"]: s for s in files.walk(workflow.get("steps", [])) if s["type"] == "gate"}
    return any(
        step.key in gates
        and step.position > position
        and step.state == "succeeded"
        and (step.output or {}).get("answer") in of_answers(gates[step.key])
        for step in steps
    )


def file_problem(steps: Iterable[tuple[tuple[Any, ...], dict]]) -> tuple[str, tuple] | None:
    """What is wrong with the `findings` of a Gate's answers, with its place, or None. `steps` are
    all Steps of the file with their places, in the order of the file.
    """
    listed = False
    for path, step in steps:
        if step["type"] == "gate" and not listed:
            for index, answer in enumerate(step["answers"]):
                if isinstance(answer, dict) and "findings" in answer:
                    return (
                        f"Step {step['id']!r}: the answer {answer['answer']!r} has `findings`, "
                        "but no earlier step returns a list of findings.",
                        (*path, "answers", index, "findings"),
                    )
        listed = listed or "findings" in step
    return None


def kept(
    does: str | None,
    listed: list[tuple[str, int]],
    marks: Mapping[tuple[str, int], str],
) -> list[dict[str, Any]]:
    """What a Gate's output keeps of the `listed` findings, each by step and number: what became
    of it. `does` is what the Answer does to findings: with none, marks don't count and all stay
    open. With one, a mark wins over it.
    """
    return [
        {
            "step": step,
            "number": number,
            "state": "open" if does is None else marks.get((step, number), does),
        }
        for step, number in listed
    ]


def overruled_by(output: Any) -> dict[tuple[str, int], tuple[str, str]]:
    """What a Gate's output says you did to findings, by step and number: the state, and your note
    as the reason.
    """
    if not isinstance(output, dict):
        return {}
    reason = str(output.get("note") or "").strip() or NO_NOTE
    return {
        (e["step"], int(e["number"])): (e["state"], reason)
        for e in output.get("findings") or []
        if e["state"] in STATES
    }


def laid_on(
    key: str, findings: list[dict], yours: Mapping[tuple[str, int], tuple[str, str]]
) -> list[dict]:
    """The list of the step `key` with your overruling on it: each open blocking finding you
    overruled has that state, and your reason. One the list calls anything else keeps that.
    """
    result = []
    for finding in findings:
        mine = yours.get((key, int(finding["number"])))
        if mine and finding["grade"] == "blocking" and finding["state"] == "open":
            finding = {**finding, "state": mine[0], "reason": mine[1]}
        result.append(finding)
    return result
