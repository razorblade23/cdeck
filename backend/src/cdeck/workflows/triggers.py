"""Label Triggers (ADR-0036, ADR-0018): which Workflows have a live Trigger on a Project.

A Trigger fires only when you add its Label in cdeck's pages, which `label_triggers` carries out;
no label on GitHub does. This module tells a Workflow's Trigger live, disabled or clashing.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence

from cdeck.workflows import files
from cdeck.workflows.files import WorkflowFile
from cdeck.workflows.validation_context import ValidationContext

LIVE, DISABLED, CLASHING = "live", "disabled", "clashing"


def fold(label: str) -> str:
    """GitHub does not tell labels apart by case."""
    return label.casefold()


def states(workflows: Iterable[WorkflowFile]) -> dict[str, str]:
    """The state of each Workflow's Trigger, by file id, for the Workflows of one Project; those
    without a Trigger, or with an invalid file, are left out.

    Two live Triggers naming the same label clash, and neither is then live.
    """
    triggered = [w for w in workflows if w.error is None and w.trigger_label is not None]
    by_label: dict[str, list[WorkflowFile]] = defaultdict(list)
    for workflow in triggered:
        if workflow.trigger_enabled:
            assert workflow.trigger_label is not None
            by_label[fold(workflow.trigger_label)].append(workflow)
    result = {w.id: DISABLED for w in triggered if not w.trigger_enabled}
    for group in by_label.values():
        for workflow in group:
            result[workflow.id] = LIVE if len(group) == 1 else CLASHING
    return result


def states_across_projects(
    workflows: Sequence[WorkflowFile], project_names: Collection[str]
) -> dict[str, str]:
    """The state of each Workflow's Trigger, by file id, for the files of every Project: a clash
    is only between files naming the same Project, and a file clashing in any of them clashes.
    """
    result: dict[str, str] = {}
    for name in project_names:
        for file_id, state in states(w for w in workflows if w.names_project(name)).items():
            if result.get(file_id) != CLASHING:
                result[file_id] = state
    return result


def live_triggers(project_name: str, context: ValidationContext) -> dict[str, WorkflowFile]:
    """The Workflows with a live Trigger on the Project, read now, by the case-folded label."""
    found = files.read_all(context)
    named = [w for w in found if w.names_project(project_name)]
    state = states(named)
    return {fold(w.trigger_label): w for w in named if state.get(w.id) == LIVE and w.trigger_label}
