"""What an Agent that resolves a Combine step's Conflicts is told and has to give back, and what
cdeck says of it (ADR-0038). Nothing here touches git or the database: `steps` carries
the step out, `conflicts` starts and takes the Attempt, and `gate` finishes it.
"""

from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any, NamedTuple

from cdeck.git import FileDifference, OpenConflict
from cdeck.workflows import rendering
from cdeck.workflows.branch_merging.record import CombineMerge
from cdeck.workflows.combining import entry_text

# The key of the Gate cdeck adds to a Run whose Combine step has a Resolution begins with this. A
# file's Step can't have a colon in its id, so no file's Step has such a key.
GATE_PREFIX = "cdeck:combine:"
# The Answers of that Gate: `go` keeps the step's Resolutions, `no` puts the branch back.
GO, NO = "go", "no"


def is_gate_key(key: str) -> bool:
    """Whether a Step with this key is the Gate cdeck wrote for a Combine step."""
    return key.startswith(GATE_PREFIX)


def gate_key(combine_key: str) -> str:
    """The key of the Gate cdeck writes after the Combine step with this key."""
    return f"{GATE_PREFIX}{combine_key}"


# The most characters kept of the difference of one file, which are stored with the Run.
MAX_DIFFERENCE_CHARACTERS = 20_000

RESOLVED, CANNOT_RESOLVE, ASKING = "resolved", "cannot_resolve", "asking"

# Why a Combine step that may have an Agent resolve its Conflicts failed, in words, where they
# differ from those of a step that merges alone: once it has merged something, the branch is put
# back, and what became of it is said after them.
FAILURE_TEXT = {
    "combine_conflict": "The Child Runs' branches do not merge.",
    "worktree_dirty": "The Task's Worktree has unfinished work.",
    "branch_not_restored": "The Task's branch could not be put back as it was.",
    # Of a Child Run's step that merges its blockers (ADR-0049): all of the merges are put back.
    "blockers_conflict": "The Child Runs this one builds on do not merge.",
    # Of a Merge step's round of resolving (ADR-0068). Short, so that the Agent's reason, which
    # follows, is in the Notification.
    "merge_conflict": "The Conflict with the default branch was not resolved.",
}


class Merge(NamedTuple):
    """The merge an Agent resolves, for whatever it merges: `merged`, a branch, is merged `onto`
    another, which is checked out. The caller chooses what follows: whether a `gate` is added for
    the user to answer after the Agent resolved it, and whether the Agent may ask (`asking`) where
    only the user can settle what it is told.
    """

    onto: str
    merged: str
    gate: bool
    asking: bool

    @classmethod
    def of(cls, merging: CombineMerge, *, gate: bool, asking: bool) -> "Merge":
        """The merge an Attempt's `merging` records."""
        return cls(merging.branch, merging.child_branch, gate, asking)


class Context(NamedTuple):
    """What the Agent's prompt carries of the work on each side of the merge: the heading and text
    of the Task the merge is for, and the Child Tasks whose work `onto` holds already and those
    `merged` brings.
    """

    task_heading: str
    task_text: str
    onto: list["Child"]
    merged: list["Child"]
    # What is said of a side with no Task to tell of.
    no_onto: str = "No Child Task's work: only what the branch held before."
    no_merged: str = "No Child Task's work: only what the branch held before."


def output_schema(asking: bool) -> dict[str, Any]:
    """What the Agent gives back. Every field is required and no other allowed, which Codex
    insists on. Where it may not ask, it has no `asking` outcome and no `questions`.
    """
    properties: dict[str, Any] = {
        "outcome": {
            "type": "string",
            "enum": [RESOLVED, CANNOT_RESOLVE, ASKING] if asking else [RESOLVED, CANNOT_RESOLVE],
        },
        "files": {
            "type": "array",
            "description": "One entry for each file in conflict."
            + (" Empty where you ask." if asking else ""),
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["path", "reason"],
                "properties": {
                    "path": {"type": "string", "description": "The path as the prompt lists it."},
                    "reason": {
                        "type": "string",
                        "description": "How you resolved this file, and why that way.",
                    },
                },
            },
        },
        "reason": {
            "type": "string",
            "description": "Why the conflict can't be resolved. Empty otherwise.",
        },
    }
    if asking:
        properties["questions"] = {
            "type": "string",
            "description": "What you ask the user, each question with the answer you recommend. "
            "Empty where you don't ask.",
        }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["outcome", "files", "reason", *(["questions"] if asking else [])],
        "properties": properties,
    }


OUTPUT = output_schema(True)


def agent_definition(definition: dict[str, Any], asking: bool = True) -> dict[str, Any]:
    """The Combine step as its Attempts are carried out: an Agent step that changes files, with the
    settings of its `resolve` and cdeck's own output schema. cdeck writes the prompt of each.
    """
    return {
        **definition["resolve"],
        "id": definition["id"],
        "type": "agent",
        "changes_files": True,
        "output": output_schema(asking),
    }


class Child(NamedTuple):
    """A Child Task as its Run held it: its text, and the `summary` its Run ended with."""

    text: str
    summary: str | None


def prompt(
    merge: Merge,
    worktree: str,
    paths: Iterable[str],
    context: Context,
    refusal: str | None = None,
    *,
    said: str = "(nothing)",
) -> str:
    """What the Agent is told of one merge that met a Conflict, with the work on each side as the
    `context` has it. `refusal` is the note the user turned the step's last Resolutions down with,
    and `said` what they said during the Run. It is told of `ASKING` only where the merge offers it.
    """
    branch, child_branch = merge.onto, merge.merged
    ours, theirs = context.onto, context.merged
    asking = merge.asking
    outcomes = (
        f"`{RESOLVED}`, `{ASKING}` or `{CANNOT_RESOLVE}`"
        if asking
        else (f"`{RESOLVED}` or `{CANNOT_RESOLVE}`")
    )
    empty_files = " Empty where you ask." if asking else ""
    rule = _ASKING_RULE if asking else _NO_ASKING_RULE
    no_help = " and no answer of the user's would help" if asking else ""
    read = (
        "The user reads these before they accept your work."
        if merge.gate
        else "The user reads these on the Run page afterwards."
    )
    listed = "\n".join(f"- {path}" for path in paths)
    return f"""\
A merge met a conflict. Resolve it by editing files. cdeck began the merge and left it open in \
this checkout, and commits the result itself once you are done.

The branch `{child_branch}` is being merged onto the branch `{branch}`, which is checked out at \
{worktree}. The files in conflict, by their path from there:

{listed}

In a file with conflict markers, the lines from ` are those of \
`{branch}`, and the lines from there to `>>>>>>>` those of `{child_branch}`. A listed file without \
markers is in conflict too, such as a binary one or one that a side deleted or renamed: decide \
what it is to hold, or whether it is to be there. The result has to do what both sides set out \
to do, which the Tasks below say.

Rules:

- Only edit files. Edit others than those in conflict too where the combined code needs it, and \
no more than it needs.
- Do not commit, do not merge or end the merge, and do not make, move or switch branches.
- Leave no conflict marker and no stray file: every file that git does not ignore is committed.
{rule}- Do not guess. If you can't resolve the conflict{no_help}, answer `{CANNOT_RESOLVE}`.

Give back:

- `outcome`: {outcomes}.
- `files`: for every file in conflict, its `path` as listed above and the `reason`: how you \
resolved it, and why that way. {read}{empty_files}
- `reason`: why the conflict can't be resolved. Empty otherwise.
{_QUESTIONS if asking else ""}{_refusal(refusal)}
# {context.task_heading}

{context.task_text}

# Already on `{branch}`

{_children(ours, context.no_onto)}

# Being merged from `{child_branch}`

{_children(theirs, context.no_merged)}

{rendering.said_text(said, "#")}"""


_ASKING_RULE = f"""\
- If the two sides contradict each other, so that the result can't do what both set out to do and \
only the user can say which is to hold, do not settle that yourself: answer `{ASKING}`. Never ask \
because edits merely touch the same lines, nor about anything the Tasks, the code or an earlier \
answer of the user settle.
"""

_NO_ASKING_RULE = f"""\
- You cannot ask: nobody is there to answer, and no one reviews your work before the merge \
is kept. \
Settle it from what the Tasks and the code say, and where they leave it open, answer \
`{CANNOT_RESOLVE}`.
"""

_QUESTIONS = """\
- `questions`: what you ask, for someone who hasn't seen the code: where the two sides contradict \
each other, what either choice means, and for every question the answer you recommend. Your edits \
are dropped then, and the conflict is resolved afresh with the answer. Empty where you don't ask.
"""


def _refusal(note: str | None) -> str:
    if note is None:
        return ""
    return f"""
# The user's note on the last try

The conflicts of combining these branches were resolved before, and the user turned that down. It \
was undone, and this is another try. Their note is about all of those conflicts, so a part of it \
may be about another merge than this one:

{note}
"""


def _children(children: list[Child], none: str) -> str:
    """The Tasks one after the other, or `none` where there is none."""
    if not children:
        return none
    return "\n\n---\n\n".join(
        child.text
        + (
            f"\n\nWhat was done, as its Agent summed it up:\n{child.summary}"
            if child.summary
            else ""
        )
        for child in children
    )


def merge_named(merging: CombineMerge | None) -> str | None:
    """The merge an Attempt is for, in words, or None for one that is for none (an Attempt of a
    Merge step has none).
    """
    if merging is None:
        return None
    return f"merging {merging.child_branch} onto {merging.branch}"


def reasons_given(output: dict[str, Any]) -> dict[str, str]:
    """The reason the Agent gave for each file, by path, without those that say nothing."""
    return {
        file["path"].strip().removeprefix("./"): reason
        for file in output["files"]
        if (reason := file["reason"].strip())
    }


def problem(output: dict[str, Any], conflict: OpenConflict, worktree: str) -> str | None:
    """Why what the Agent gave back does not resolve the Conflict, in words, or None if it does as
    far as cdeck can tell.
    """
    if output["outcome"] != RESOLVED:
        why = output["reason"].strip() or "It gave no reason."
        return f"The Agent could not resolve the Conflict: {why}"
    given = reasons_given(output)
    if unexplained := [path for path in conflict.paths if path not in given]:
        return f"The Agent did not say how it resolved: {', '.join(unexplained)}."
    if marked := [path for path in conflict.paths if _holds_markers(conflict, worktree, path)]:
        return f"The Agent left conflict markers in: {', '.join(marked)}."
    return None


def _holds_markers(conflict: OpenConflict, worktree: str, path: str) -> bool:
    file = Path(worktree, path)
    if file.is_symlink() or not file.is_file():
        return False
    try:
        return conflict.holds_markers(path, file.read_bytes())
    except OSError:  # git can't commit it either, and says why
        return False


def commit_message(branch: str, child_branch: str, paths: Iterable[str]) -> str:
    listed = "\n".join(f"- {path}" for path in paths)
    return (
        f"Merge {child_branch} onto {branch}, its Conflict resolved by an Agent\n\n"
        f"An Agent resolved the Conflict that merging {child_branch} onto {branch} met, in:\n\n"
        f"{listed}\n"
    )


def result_entry(resolution: dict[str, Any]) -> dict[str, Any]:
    """A Resolution as the step's result lists it, which leaves out the Agent's reasons and what
    its Gate shows.
    """
    return {key: value for key, value in resolution.items() if key not in ("reasons", "shown")}


def _kept(difference: FileDifference) -> dict[str, Any]:
    """The difference as it is stored: a very long one is cut, with the count of its lines that are
    not there whole.
    """
    text, left_out = difference.text, 0
    if len(text) > MAX_DIFFERENCE_CHARACTERS:
        text = text[:MAX_DIFFERENCE_CHARACTERS]
        # After a whole line, unless that drops most of what there is room for.
        if (end := text.rfind("\n")) >= MAX_DIFFERENCE_CHARACTERS // 2:
            text = text[: end + 1]
        left_out = difference.text.count("\n") + 1 - text.count("\n")
        text = text.removesuffix("\n")
    return {**asdict(difference), "text": text, "lines_left_out": left_out}


def shown(
    merging: CombineMerge,
    reasons: dict[str, str],
    onto: list[FileDifference],
    merged: list[FileDifference],
    others: list[FileDifference],
) -> dict[str, Any]:
    """What the Gate shows of one Conflict an Agent resolved (the API's `ResolutionRead`), stored
    whole, as git may drop the commits once a `no` has put the branch back. `onto` and `merged` are
    how each file in Conflict differs from the side merged onto and the one that was merged, and
    `others` how the Agent changed any other file. An Attempt begun before cdeck noted the Child
    Tasks of each side has none.
    """
    return {
        "onto": {"branch": merging.branch, "children": merging.onto},
        "merged": {"branch": merging.child_branch, "children": merging.merged},
        "files": [
            {
                "path": against_onto.path,
                "reason": reasons[against_onto.path],
                "against_onto": _kept(against_onto),
                "against_merged": _kept(against_merged),
            }
            for against_onto, against_merged in zip(onto, merged, strict=True)
        ],
        "other_files": [_kept(other) for other in others],
    }


def gate_message(branch: str, resolutions: list[dict[str, Any]]) -> str:
    """What the Gate says: each Conflict's branches and files, and the Agent's reasons."""
    count = len(resolutions)
    parts = [
        f"An Agent resolved {count} {'Conflict' if count == 1 else 'Conflicts'} on {branch}. "
        "Review the code as you would a stranger's Pull request before you answer."
    ]
    for resolution in resolutions:
        lines = [
            f"Merging {resolution['child_branch']} ({entry_text(resolution)}) onto {branch}, "
            f"commit {resolution['merge_commit'][:8]}. The Agent's reasons:",
            *(f"- {path}: {resolution['reasons'][path]}" for path in resolution["files"]),
        ]
        if resolution["other_files"]:
            lines.append(f"It also changed: {', '.join(resolution['other_files'])}.")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def answer_effects(gate: dict[str, Any]) -> dict[str, str]:
    """What each Answer of the Gate will do, by its name."""
    branch, start = gate["branch"], gate["start"][:8]
    return {
        GO: (
            f"Keeps the merges on {branch}, the Agent's included, with any commit you have added "
            "since, and the Run carries on. It is refused while a Session is open on the Task, if "
            "the Worktree has uncommitted or untracked files, or if the branch no longer holds the "
            "commit of a combined Child Task."
        ),
        NO: (
            f"Puts {branch} back at {start}, where it was before the step, which drops every merge "
            "of the step, and fails the Run. If you have changed the branch or its files since, "
            "they are left alone."
        ),
    }


def protected_message(merge: Merge, paths: Iterable[str]) -> str:
    """Why no Agent was begun for a Conflict with files in it that none may write."""
    branch, child_branch = merge.onto, merge.merged
    return (
        f"Merging {child_branch} onto {branch} conflicts in files no Agent may write: "
        f"{', '.join(paths)}. Only you can resolve them: merge {child_branch} yourself in a "
        "Session, then Retry."
    )


def retry_note(kept: list[dict[str, Any]], seen: set[str]) -> str | None:
    """What a Retry will do with the Resolutions that stay on the branch, None if there are none.
    `seen` are the merge commits of those a Gate has shown.
    """
    parts = []
    for shown, then in (
        (True, "You have seen that, so a Retry takes it without another Gate."),
        (False, "No Gate has shown you that yet, so a Retry shows it At a Gate."),
    ):
        if found := [r["child_branch"] for r in kept if (r["merge_commit"] in seen) == shown]:
            parts.append(
                f"How the Agent resolved merging {', '.join(found)} stays on the branch. {then}"
            )
    return " ".join(parts) or None
