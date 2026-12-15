"""`cdeck task show`: one Task, as an Agent is best told it."""

import argparse
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.errors import CliError
from cdeck.cli.projects import resolve_project
from cdeck.cli.references import find_task_id, parse_reference, task_name

NAME = "show"
HELP = "Show a Task: its text, Labels and, for a Linked Task, the Issue's Comments."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("task", help="T-42, or '#42' for the Linked Task of an Issue")


def run(ctx: Context, args: argparse.Namespace) -> None:
    ref = parse_reference(args.task)
    task_id = find_task_id(ctx, ref, lambda: resolve_project(ctx, args.project))
    task = ctx.api.get(f"/tasks/{task_id}")
    if args.project is not None:
        project = resolve_project(ctx, args.project)
        if task["project_id"] != project["id"]:
            raise CliError(f"{task_name(task)} is not a Task of the Project {args.project!r}.")
    comments, comments_error = _comments(ctx, task)
    notes = ctx.api.get(f"/tasks/{task['id']}/notes")
    if args.json:
        ctx.say_json(
            {**task, "comments": comments, "comments_error": comments_error, "notes": notes}
        )
    else:
        ctx.say(_text(task, comments, comments_error, notes))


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
) -> str:
    names = [label["name"] for label in task["labels"]]
    names += [name for name in task["issue_labels"] or [] if name not in names]
    issue = "none (a Local Task)"
    if task["issue_number"] is not None:
        issue = f"#{task['issue_number']}" + (f" {task['issue_url']}" if task["issue_url"] else "")
    lines = [
        f"{task_name(task)}: {task['title']}",
        f"Issue: {issue}",
        f"Column: {task['column']}",
        f"Labels: {', '.join(names) if names else 'none'}",
        "",
        task["body"].strip() if task["body"] and task["body"].strip() else "(no text)",
    ]
    if comments_error is not None:
        lines += ["", f"Comments: could not be read ({comments_error})"]
    elif comments is not None:
        lines += ["", *_comment_lines(comments)]
    lines += ["", *_note_lines(notes)]
    return "\n".join(lines)


def _note_lines(notes: list[dict[str, Any]]) -> list[str]:
    if not notes:
        return ["Notes: none"]
    lines = [f"Notes ({len(notes)}):"]
    for note in notes:
        who = "an Agent" if note["author"] == "agent" else "you"
        edited = ", edited" if note["edited_at"] else ""
        lines += ["", f"{who}, {note['created_at']}{edited}:", *_indented(note["text"])]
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
