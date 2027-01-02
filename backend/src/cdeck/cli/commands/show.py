"""`cdeck task show`: one Task, as an Agent is best told it."""

import argparse
from typing import Any

from cdeck.cli import note_lines
from cdeck.cli.commands.names import task_of
from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.json_output import task_json, without_task_ids
from cdeck.cli.project_tasks import label_names, place_name
from cdeck.cli.references import task_name
from cdeck.note_category import CATEGORIES, PLAIN

NAME = "show"
HELP = "Show a Task: its text, Labels and, for a Linked Task, the Issue's Comments."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")
    notes = parser.add_mutually_exclusive_group()
    notes.add_argument(
        "--notes",
        metavar="LIST",
        help="print only the current Notes of these Categories in full, as `spec,brief`; "
        "`plain` for those without one",
    )
    notes.add_argument(
        "--note", metavar="NOTE", type=int, help="print only this Note, also if Superseded"
    )


def run(ctx: Context, args: argparse.Namespace) -> None:
    wanted = None if args.notes is None else _categories(args.notes)
    task = ctx.api.get(f"/tasks/{task_of(ctx, args)['id']}")
    notes = ctx.api.get(f"/tasks/{task['id']}/notes")
    if args.note is not None:
        _show_note(ctx, args, task, notes)
        return
    comments, comments_error = _comments(ctx, task)
    if args.json:
        if wanted is not None:
            notes = [n for n in notes if n["superseded"] is None and _category(n) in wanted]
        ctx.say_json(
            {
                **task_json(task),
                "comments": comments,
                "comments_error": comments_error,
                "notes": without_task_ids(notes),
            }
        )
    else:
        ctx.say(_text(task, comments, comments_error, notes, wanted))


def _categories(listed: str) -> set[str]:
    wanted = {name.strip() for name in listed.split(",") if name.strip()}
    unknown = sorted(wanted - {*CATEGORIES, PLAIN})
    if unknown or not wanted:
        raise CliError(
            f"There is no Category {', '.join(map(repr, unknown)) or repr(listed)}. Use "
            f"{', '.join(CATEGORIES)} or {PLAIN}, with commas between."
        )
    return wanted


def _category(note: dict[str, Any]) -> str:
    return note["category"] or PLAIN


def _show_note(
    ctx: Context, args: argparse.Namespace, task: dict[str, Any], notes: list[dict[str, Any]]
) -> None:
    note = next((n for n in notes if n["id"] == args.note), None)
    if note is None:
        raise CliError(
            f"{task_name(task)} has no Note {args.note}. "
            f"`cdeck task show {task_name(task)}` lists its Notes."
        )
    if args.json:
        ctx.say_json(without_task_ids(note))
        return
    mark = note_lines.superseded_by(note)
    heading = note_lines.heading(note) + (f", {mark}" if mark else "")
    ctx.say("\n".join([f"{heading}:", *_indented(note["text"])]))


def _comments(ctx: Context, task: dict[str, Any]) -> tuple[dict | None, str | None]:
    """The Issue's Comments of a Linked Task, or why they could not be read."""
    if task["issue_number"] is None:
        return None, None
    try:
        return ctx.api.get(f"/tasks/{task['id']}/comments"), None
    except CliError as error:  # GitHub being out of reach is no reason not to show the Task
        return None, error.message


def _text(
    task: dict[str, Any],
    comments: dict | None,
    comments_error: str | None,
    notes: list[dict[str, Any]],
    wanted: set[str] | None,
) -> str:
    names = label_names(task)
    issue = "none (a Local Task)"
    if task["issue_number"] is not None:
        issue = f"#{task['issue_number']}" + (f" {task['issue_url']}" if task["issue_url"] else "")
    lines = [
        f"{task_name(task)}: {task['title']}",
        f"Issue: {issue}",
        f"Column: {place_name(task)}",
        f"Labels: {', '.join(names) if names else 'none'}",
        *_assessment_lines(task),
        f"Priority: {task['priority'].capitalize()}, {_priority_source(task)}",
        *_graph_lines(task),
        "",
        task["body"].strip() if task["body"] and task["body"].strip() else "(no text)",
    ]
    if comments_error is not None:
        lines += ["", f"Comments: could not be read ({comments_error})"]
    elif comments is not None:
        lines += ["", *_comment_lines(comments)]
    lines += ["", *_note_lines(task, notes, wanted)]
    return "\n".join(lines)


def _assessment_lines(task: dict[str, Any]) -> list[str]:
    """The Task's Assessment, and the Track the Project's rules give it."""
    if task.get("kind") is None:
        return ["Assessment: none (untriaged)"]
    areas = ", ".join(task["areas"]) or "none"
    return [
        f"Assessment: Kind {task['kind']}, Effort {task['effort']}, Areas {areas}",
        f"Track: {task['track']}",
    ]


def _priority_source(task: dict[str, Any]) -> str:
    match task["priority_source"]:
        case "task":
            return "set on this Task"
        case "parent":
            return f"from the Parent Run of T-{task['priority_parent_number']}"
        case "track":
            return f"from Track {task['track']}"
    return "the default for an untriaged Task"


def _graph_lines(task: dict[str, Any]) -> list[str]:
    """Where the Task stands among others: its parent, Child Tasks, blockers and what it blocks."""
    parent = (
        f"T-{task['parent_number']} {task['parent_title']}"
        if task["parent_number"] is not None
        else "none"
    )
    lines = [f"Parent: {parent}"]
    children = task["children"]
    if children:
        progress = task["child_progress"]  # None where all of them wait in Intake
        done = f" ({progress['done']} of {progress['total']} done)" if progress else ""
        lines.append(f"Child Tasks{done}:")
        waits = any(one["column"] == "intake" for one in [*task["ancestors"], task])
        lines += [f"  {task_name(c)}  {_child_state(c, waits)}  {c['title']}" for c in children]
    else:
        lines.append("Child Tasks: none")
    if task["blocked_by"]:
        lines.append("Blocked by (Blocked):" if task["blocked"] else "Blocked by (all done):")
    else:
        lines.append("Blocked by: none")
    lines += [f"  {task_name(b)}  {_blocker_state(b)}  {b['title']}" for b in task["blocked_by"]]
    if task["blocks"]:
        lines.append("Blocks:")
        lines += [f"  {task_name(b)}  {_blocker_state(b)}  {b['title']}" for b in task["blocks"]]
    else:
        lines.append("Blocks: none")
    claim = task.get("claim")
    if claim:
        number = claim["holder_task_number"]
        holder = "a deleted Task" if number is None else f"T-{number}"
        lines.append(f"Claimed by: the Session on {holder}")
    return lines


def _child_state(child: dict[str, Any], parent_in_intake: bool) -> str:
    """`done` or `open`, but `intake` for a Child Task that does not count as open yet, waiting
    there under a Parent Task that is not in Intake.
    """
    if child["column"] == "done":
        return "done"
    return "intake" if child["column"] == "intake" and not parent_in_intake else "open"


def _blocker_state(blocker: dict[str, Any]) -> str:
    if blocker["column"] != "done":
        return "open"
    return "done (wontfix)" if blocker["wontfix"] else "done"


def _note_lines(
    task: dict[str, Any], notes: list[dict[str, Any]], wanted: set[str] | None
) -> list[str]:
    """Each current Note in full, or with `wanted` those of these Categories, and every other Note
    as one line.
    """
    if not notes:
        return ["Notes: none"]
    lines = [f"Notes ({len(notes)}):"]
    folded = False
    for note in notes:
        heading = note_lines.heading(note)
        mark = note_lines.superseded_by(note)
        if mark is not None:
            lines += ["", f"{heading}: {mark}"]
            folded = True
        elif wanted is not None and _category(note) not in wanted:
            lines += ["", f"{heading}: not shown ({len(note['text']):,} characters)"]
            folded = True
        else:
            lines += ["", f"{heading}:", *_indented(note["text"])]
    if folded:
        lines += ["", f"Read one with `cdeck task show {task_name(task)} --note <number>`."]
    return lines


def _comment_lines(comments: dict) -> list[str]:
    shown = comments["comments"]
    hidden = comments["hidden_count"]
    heading = f"Comments ({len(shown)})" if shown else "Comments: none"
    if hidden:
        heading += f", {hidden} hidden on GitHub" if shown else f" ({hidden} hidden on GitHub)"
    lines = [heading + (":" if shown else "")] if shown else [heading]
    for comment in shown:
        who = comment["author"] or "a deleted account"
        lines += ["", f"{who}, {comment['created_at']}:", *_indented(comment["text"])]
    return lines


def _indented(text: str) -> list[str]:
    return [f"  {line}".rstrip() for line in text.strip().splitlines()]
