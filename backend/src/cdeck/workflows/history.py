"""`{{ history }}`: what the Runs of a Task have done so far, as Markdown built from the database
only, for a Step that has to tell of it, such as one that writes a Pull request's description.

Every Run of the Task up to and including the Step's own is told, oldest first, and after the Step
that began them its Child Runs. Of each Run it tells the Steps that have ended: the outcome, the
output, the Verify results and the questions that were answered. No paths of records or Worktrees,
no conversation ids and no costs. It fails no Step: what is odd is told as it is.

The whole is at most `MAX_HISTORY_CHARACTERS`. Where it is longer, the long values are cut, all to
the same length, and every Step is still named; where even that is too long, the oldest Steps are
left out.
"""

import json
from collections.abc import Callable
from typing import Any, NamedTuple

from sqlmodel import Session, and_, col, or_, select

from cdeck.board import task_numbers
from cdeck.workflows import findings
from cdeck.workflows.combining import entries, entry_text, resolved_text
from cdeck.workflows.models import Attempt, Run, Step

MAX_HISTORY_CHARACTERS = 60_000
MAX_HEADING_CHARACTERS = 200  # of a title or a name in a heading
NOTHING = "(nothing has been done yet)"

_ENDED = ("succeeded", "failed", "cancelled", "skipped")
_ENTRY_STEPS = ("combine", "blockers")  # whose outputs hold lists of Child Task entries


class _Value(NamedTuple):
    """Text that may be cut. A plain `str` part of a block is never cut."""

    text: str


class _Block(NamedTuple):
    """What is kept or left out as one: a Step, or nothing but its headings, for a Run of which
    there is no Step to tell. `headings` are those of the Run and Child Run it is under, each
    written before the first block under it.
    """

    headings: tuple[str, ...]
    parts: list[str | _Value]
    is_step: bool


def history(db: Session, run: Run) -> str:
    """What `{{ history }}` stands for in a Step of this Run."""
    up_to_this = and_(col(Run.task_id) == run.task_id, col(Run.id) <= run.id)
    of_task = select(Run.id).where(up_to_this)
    query = (
        select(Run)
        .where(or_(up_to_this, col(Run.parent_run_id).in_(of_task)))
        .order_by(col(Run.id))
    )
    runs = list(db.exec(query))

    steps: dict[int, list[Step]] = {}
    ids = [r.id for r in runs]
    for step in db.exec(
        select(Step)
        .where(col(Step.run_id).in_(ids), col(Step.state).in_(_ENDED))
        .order_by(col(Step.position), col(Step.id))
    ):
        steps.setdefault(step.run_id, []).append(step)

    attempts: dict[int, list[Attempt]] = {}
    for attempt in db.exec(
        select(Attempt)
        .where(col(Attempt.step_id).in_([s.id for found in steps.values() for s in found]))
        .order_by(col(Attempt.number))
    ):
        attempts.setdefault(attempt.step_id, []).append(attempt)

    own = [r for r in runs if r.task_id == run.task_id and r.id <= run.id]
    own_ids = {r.id for r in own}
    children: dict[int, list[Run]] = {}
    for child in runs:
        if child.parent_run_id in own_ids and child.id not in own_ids:
            children.setdefault(child.parent_run_id, []).append(child)
    if len(own) == 1 and not steps.get(run.id) and not children:
        return NOTHING
    numbers = task_numbers.numbers_of(db, [c.task_id for found in children.values() for c in found])

    listed = {r.id: findings.fields_in(r.workflow) for r in runs}

    def step_block(step: Step, headings: tuple[str, ...], level: str) -> _Block:
        parts = _step(db, step, attempts.get(step.id, []), level, listed[step.run_id].get(step.key))
        return _Block(headings, parts, True)

    blocks: list[_Block] = []
    for one in own:
        name = _short(one.workflow_name)
        heading = (
            f"## This Run: {name}" if one.id == run.id else f"## Earlier Run: {name} ({one.state})"
        )
        blocks += _blocks_of_run(
            (heading,),
            steps.get(one.id, []),
            children.get(one.id, []),
            steps,
            numbers,
            step_block,
        )
    return _within_cap(blocks)


def _blocks_of_run(
    headings: tuple[str, ...],
    recorded: list[Step],
    children: list[Run],
    steps: dict[int, list[Step]],
    numbers: dict[int, int],
    step_block: Callable[[Step, tuple[str, ...], str], _Block],
) -> list[_Block]:
    """The blocks of a Run of the Task, its Child Runs after the Step that began them."""
    after = {step.key: step.id for step in recorded}  # the last of each key
    under: dict[int | None, list[Run]] = {}
    for child in children:
        under.setdefault(after.get(child.parent_step_key or ""), []).append(child)

    def child_blocks(child: Run) -> list[_Block]:
        task = task_numbers.name(numbers.get(child.task_id))
        heading = f"### Child Run on {task} {_short(child.task_title)} ({child.state})"
        inner = (*headings, heading)
        found = [step_block(step, inner, "####") for step in steps.get(child.id, [])]
        return found or [_Block(inner, [], False)]

    blocks: list[_Block] = []
    for step in recorded:
        blocks.append(step_block(step, headings, "###"))
        for child in under.get(step.id, []):
            blocks += child_blocks(child)
    for child in under.get(None, []):
        blocks += child_blocks(child)
    return blocks or [_Block(headings, [], False)]


def _step(
    db: Session, step: Step, attempts: list[Attempt], level: str, list_field: str | None
) -> list[str | _Value]:
    """The parts of one Step. `list_field` is the output field that holds its findings, if any."""
    in_pass = "" if step.pass_number is None else f", Pass {step.pass_number}"
    parts: list[str | _Value] = [
        f"{level} Step {_short(step.key)} ({step.type}){in_pass}: {step.state}"
    ]

    def told(label: str, text: str | None) -> None:
        if text and text.strip():
            parts.extend((f"{label}:", _Value(text)))

    if step.state == "failed":
        told("Why it failed", step.failure_message or step.failure_reason)
    elif step.state == "skipped":
        told("Why it was skipped", step.skip_reason)
    elif step.state == "succeeded":
        told("Its Guard stopped the Run", step.guard_message)

    # What a Delegate step gives are the ids of its Child Runs, which are told after it.
    output = (
        None if step.type == "delegate" else task_numbers.read_output(db, step.type, step.output)
    )
    if output is not None and not isinstance(output, dict):
        output = {"output": output}
    for name, value in (output or {}).items():
        if step.type == "combine" and name in ("branch", "tip", "held"):
            continue
        if step.type in _ENTRY_STEPS and name in ("combined", "left_out", "resolved"):
            told(_short(name), _entries(name, value))
        elif name == list_field and isinstance(value, list):
            told(_short(name), findings.text(value))
        else:
            told(_short(name), _text(value))

    for attempt in attempts:
        told(f"Verify, Attempt {attempt.number}", _verified(attempt))
    for attempt in attempts:
        if attempt.questions and attempt.answer is not None:
            told("Asked the user", attempt.questions)
            told("The user answered", attempt.answer)
    return parts


def _text(value: Any) -> str:
    """A field of an output as told, nothing for an empty one."""
    if value is None or value == {}:
        return ""
    if isinstance(value, list):
        return "\n".join(
            filter(None, (_text(item) if _plain(item) else _json(item) for item in value))
        )
    if isinstance(value, dict):
        return _json(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _plain(value: Any) -> bool:
    return not isinstance(value, dict | list)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _entries(name: str, value: Any) -> str:
    """The entries of a `combined`, `left_out` or `resolved` list, one to a line."""
    lines = []
    for entry in entries(value):
        try:
            line = resolved_text(entry) if name == "resolved" else entry_text(entry)
        except (AttributeError, KeyError, TypeError):
            line = _json(entry)
        lines.append(line or "a Child Run that is gone")
    return "\n".join(lines) if lines else _text(value)


def _verified(attempt: Attempt) -> str:
    """What came of the Verify commands of the Attempt, without their output; nothing where none
    were run to their end.
    """
    found = attempt.verification
    if not isinstance(found, dict) or "passed" not in found:
        return ""
    lines = ["passed" if found["passed"] else "failed"]
    of_round = attempt.verify_round
    if of_round:
        lines[0] += f" (round {of_round.get('number')} of {of_round.get('rounds')})"
    for command in entries(found.get("commands")):
        code = command.get("exit_code")
        if command.get("timed_out"):
            ended = "timed out"
        elif code == 0:
            ended = "passed"
        else:
            ended = "failed" if code is None else f"failed (exit code {code})"
        where = command.get("dir")
        where = "" if where in (None, "", ".") else f" in {where}"
        lines.append(f"- `{command.get('run')}`{where}: {ended}")
    if uncommitted := found.get("uncommitted"):
        lines.append(f"Uncommitted files: {_text(uncommitted).replace(chr(10), ', ')}")
    if of_round and of_round.get("summary"):
        lines.append(f"Round summary: {of_round['summary']}")
    return "\n".join(lines)


def _short(text: str) -> str:
    """A title or a name as a heading has it: on one line, and not overlong."""
    line = " ".join(str(text).split())
    if len(line) <= MAX_HEADING_CHARACTERS:
        return line
    return line[: MAX_HEADING_CHARACTERS - 1] + "…"


def _cut(text: str, length: int) -> str:
    """The text cut to `length` characters and marked, or whole where that is no longer."""
    if len(text) <= length:
        return text
    cut = f"{text[:length]}\n[… cut, {len(text) - length} more characters]"
    return cut if len(cut) < len(text) else text


def _rendered(blocks: list[_Block], length: int, left_out: int) -> str:
    lines = [f"({left_out} of the oldest Steps are left out)"] if left_out else []
    above: tuple[str, ...] = ()
    for block in blocks:
        for depth, heading in enumerate(block.headings):
            # By identity: two Runs may well have the same heading.
            if depth >= len(above) or above[depth] is not heading:
                lines.append(f"\n{heading}" if lines else heading)
        above = block.headings
        for place, part in enumerate(block.parts):
            if isinstance(part, _Value):
                lines.append(_cut(part.text, length))
            else:
                lines.append(part if place else f"\n{part}")
    return "\n".join(lines)


def _largest(low: int, high: int, fits: Callable[[int], bool]) -> int:
    """The largest number from `low` to `high` that fits, `low` being one that does."""
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    return low


def _within_cap(blocks: list[_Block]) -> str:
    cap = MAX_HISTORY_CHARACTERS

    def written(dropped: int, length: int) -> str:
        left_out = sum(block.is_step for block in blocks[:dropped])
        return _rendered(blocks[dropped:], length, left_out)

    whole = written(0, cap)
    if len(whole) <= cap:
        return whole
    dropped = 0
    if len(written(0, 0)) > cap:
        # The fewest of the oldest blocks to leave out: the last one is always kept.
        keep = _largest(1, len(blocks), lambda n: len(written(len(blocks) - n, 0)) <= cap)
        dropped = len(blocks) - keep
    length = _largest(0, cap, lambda n: len(written(dropped, n)) <= cap)
    return written(dropped, length)[:cap]
