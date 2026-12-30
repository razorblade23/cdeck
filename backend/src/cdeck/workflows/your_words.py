"""`{{ your_words }}`: everything you said in a Run, for the Steps that judge or fix the work
(ADR-0076), and for the prompts cdeck writes itself. It is gathered as the Carry-over Note is
(`carry_over_note.said`). Between a Parent Run and its Child Runs, the Parent Run also has what you
said in each Child Run, and a Child Run the note at the Gate that approved it. No model shortens
it, and nothing of an earlier Run is in it.
"""

from sqlmodel import Session, col, select

from cdeck.board import task_numbers
from cdeck.board.models import Task
from cdeck.workflows import carry_over_note
from cdeck.workflows.carry_over_note import Said
from cdeck.workflows.models import Run, Step

MAX_CHARACTERS = 20_000
_BETWEEN = "\n\n"


def your_words(db: Session, run: Run, step: Step | None) -> str:
    """The text for the `step` it is rendered for, oldest first, or `(nothing)`. The Step's own
    Asking rounds and Steering messages are left out, as its prompt has them already.
    """
    found = carry_over_note.said(db, run, without_step=step.id if step else None)
    if (approval := _approving_note(db, run)) is not None:
        found.append(approval)
    children = select(Run).where(Run.parent_run_id == run.id).order_by(col(Run.id))
    for child in db.exec(children):
        task = db.get_one(Task, child.task_id)
        heading = f"In Child Task {task_numbers.name_of(db, child.task_id)} {task.title}:\n"
        found += [e._replace(before=heading + e.before) for e in carry_over_note.said(db, child)]
    found.sort(key=lambda entry: entry.when)  # stable: each Run's own order stays
    return _fit(found) or "(nothing)"


def _approving_note(db: Session, run: Run) -> Said | None:
    """Of a Child Run: the note at its Parent Run's Gate that approved it. None where there was
    no Gate (Run children) or no note.
    """
    if run.parent_run_id is None or run.approved_at is None:
        return None
    query = (
        select(Step)
        .where(
            Step.run_id == run.parent_run_id,
            Step.key == run.approved_by_gate,
            Step.type == "gate",
            col(Step.finished_at) <= run.approved_at,
        )
        .order_by(col(Step.position).desc())
    )
    gate = db.exec(query).first()
    return None if gate is None else carry_over_note.gate_note(gate)


def _fit(found: list[Said]) -> str:
    """The entries as one text of at most `MAX_CHARACTERS`, by cutting the longest questions to
    one length. Your own words are never cut, so the text is longer where they alone are.
    """

    def joined(length: int) -> str:
        return _BETWEEN.join(f"{e.before}{_cut(e.question, length)}{e.after}" for e in found)

    low, high = 0, max((len(e.question) for e in found), default=0)
    if len(joined(high)) <= MAX_CHARACTERS:
        return joined(high)
    while low < high:  # the greatest length that fits, or 0
        middle = (low + high + 1) // 2
        if len(joined(middle)) <= MAX_CHARACTERS:
            low = middle
        else:
            high = middle - 1
    return joined(low)


def _cut(question: str, length: int) -> str:
    cut = f"{question[:length]}\n[… cut, {len(question) - length} more characters]"
    return cut if len(cut) < len(question) else question
