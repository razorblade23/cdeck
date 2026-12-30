"""The findings of a Run as its page is given them (ADR-0075)."""

from typing import Literal

from pydantic import BaseModel
from sqlmodel import Session

from cdeck.workflows import files, finding_tasks, findings, overruling
from cdeck.workflows.models import Run


class FindingTaskRead(BaseModel):
    """The Task of a deferred finding: the one made of it, or with `covers` the one that already
    covered it.
    """

    id: int
    number: int
    covers: bool


class RunFindingRead(BaseModel):
    """One finding, as its step's latest list has it."""

    number: int
    title: str
    grade: Literal["blocking", "tidy_up", "other"]
    basis: Literal["wrong_behaviour", "spec", "test", "unasked", "rule", "secret", "none"]
    where: str
    problem: str
    trigger: str
    path: str
    outcome: str
    older: bool
    state: Literal["open", "fixed", "rejected", "deferred"]
    reason: str
    covered_by: str
    # An open tidy-up that the fixer which was to settle it left.
    not_fixed: bool
    # Its state is what you made it at a Gate.
    overruled: bool
    task: FindingTaskRead | None = None


class StepFindingsRead(BaseModel):
    """The latest list of one step, and the Pass that gave it."""

    step_key: str
    step_id: int
    pass_number: int | None
    findings: list[RunFindingRead]


class GateFindingRead(BaseModel):
    """An open blocking finding that a Gate lists, to mark."""

    step_key: str
    number: int
    title: str
    where: str
    problem: str
    trigger: str
    path: str
    outcome: str


class AnswerFindingsRead(BaseModel):
    """What an Answer does to the findings listed; None where it leaves them open."""

    answer: str
    state: Literal["rejected", "deferred"] | None


class GateFindingsRead(BaseModel):
    """What a Gate with an answer that has `findings` shows of them."""

    listed: list[GateFindingRead]
    answers: list[AnswerFindingsRead]  # one for each of the Gate's answers, in its order


def read_gate_findings(db: Session, run: Run, gate: dict) -> GateFindingsRead | None:
    """What the Gate shows of the findings, or None where no answer of it has `findings`."""
    says = overruling.of_answers(gate)
    if not says:
        return None
    return GateFindingsRead(
        listed=[
            # What a finding has beyond these fields is left out.
            GateFindingRead(step_key=key, **{**finding, "number": number})
            for (key, number), finding in findings.listed_at(db, run, gate).items()
        ],
        answers=[
            AnswerFindingsRead(answer=name, state=says.get(name))
            for name in files.answer_names(gate)
        ],
    )


def read_findings(db: Session, run: Run) -> list[StepFindingsRead] | None:
    """Each step's latest list, or None where no step of the Run's Workflow has `findings`."""
    if not findings.fields_in(run.workflow):
        return None
    listed = findings.of_run(db, run)
    linked = finding_tasks.links(db, run, listed)

    def read(one: findings.StepFindings, finding: dict) -> RunFindingRead:
        link = None
        if (of_it := linked.get((one.key, int(finding["number"])))) is not None:
            task, covers = of_it
            assert task.id is not None and task.number is not None
            link = FindingTaskRead(id=task.id, number=task.number, covers=covers)
        not_fixed = finding["number"] in one.not_fixed
        overruled = int(finding["number"]) in one.overruled
        return RunFindingRead(**finding, not_fixed=not_fixed, overruled=overruled, task=link)

    return [
        StepFindingsRead(
            step_key=one.key,
            step_id=one.step_id,
            pass_number=one.pass_number,
            findings=[read(one, finding) for finding in one.findings],
        )
        for one in listed
    ]
