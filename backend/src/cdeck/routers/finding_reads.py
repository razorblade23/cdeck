"""The findings of a Run as its page is given them (ADR-0075)."""

from typing import Literal

from pydantic import BaseModel
from sqlmodel import Session

from cdeck.workflows import finding_tasks, findings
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
    task: FindingTaskRead | None = None


class StepFindingsRead(BaseModel):
    """The latest list of one step, and the Pass that gave it."""

    step_key: str
    step_id: int
    pass_number: int | None
    findings: list[RunFindingRead]


def read_findings(db: Session, run: Run) -> list[StepFindingsRead] | None:
    """Each step's latest list, or None where no step of the Run's Workflow has `findings`."""
    if not findings.fields_in(run.workflow):
        return None
    listed = findings.of_run(db, run)
    linked = finding_tasks.links(db, run, listed)

    def read(step_key: str, finding: dict) -> RunFindingRead:
        of_it = linked.get((step_key, int(finding["number"])))
        if of_it is None:
            return RunFindingRead(**finding)
        task, covers = of_it
        assert task.id is not None and task.number is not None
        link = FindingTaskRead(id=task.id, number=task.number, covers=covers)
        return RunFindingRead(**finding, task=link)

    return [
        StepFindingsRead(
            step_key=one.key,
            step_id=one.step_id,
            pass_number=one.pass_number,
            findings=[read(one.key, finding) for finding in one.findings],
        )
        for one in listed
    ]
