"""The request for an Attempt: its prompt, skill, directory, Grants, limits, model, Thinking level
and Backend.

`Runs` starts the Attempt, holds the locks and changes the states. Nothing here does, and nothing
here knows `Runs`: each function is given what it needs.
"""

from collections.abc import Mapping
from dataclasses import asdict
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from cdeck.agents.launcher import Launcher
from cdeck.agents.step_adapter import StepAdapter
from cdeck.board import backends, default_model, kinds, step_memory
from cdeck.board.models import Project, Task
from cdeck.board.projects import get_project
from cdeck.board.uploaded_files import owner_of, scope_of
from cdeck.board.worktrees import session_directory
from cdeck.git import Git
from cdeck.session_host import SessionHost
from cdeck.workflows import (
    files,
    findings,
    keeping_model,
    local_steps,
    other_tasks,
    records,
    rendering,
    settling,
    track_changes,
)
from cdeck.workflows.mcp_servers import request_servers
from cdeck.workflows.models import Run, Step
from cdeck.workflows.run_lookup import agent_of_step, changes_files_of
from cdeck.workflows.step_kinds import kind_for

# What an Agent step is held to when its file names no limit: the time and spend limit can never
# be dropped (ADR-0013).

DEFAULT_LIMITS = {"minutes": 30, "usd": 5.0, "turns": None}
DEFAULT_CODEX_TOKENS = 2_000_000


def default_limits(agent: str) -> dict[str, Any]:
    """What an Agent step is held to where its file names no limit: Codex counts tokens, with no
    spend or turns to limit (ADR-0030).
    """
    if agent == files.CODEX:
        return {"minutes": 30, "tokens": DEFAULT_CODEX_TOKENS}
    return dict(DEFAULT_LIMITS)


def merged_grants(document: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """The grants a Step names, added up: domains, paths and caches together, a switch on if any
    is, and the longest command timeout.
    """
    merged: dict[str, Any] = {
        "domains": [],
        "read": [],
        "web_tools": False,
        "unix_sockets": False,
        "command_minutes": None,
        "caches": {},
    }
    for name in names:
        grant = document.get("grants", {}).get(name, {})
        for key in ("domains", "read"):
            merged[key] += [item for item in grant.get(key, []) if item not in merged[key]]
        merged["web_tools"] = merged["web_tools"] or bool(grant.get("web_tools"))
        merged["unix_sockets"] = merged["unix_sockets"] or bool(grant.get("unix_sockets"))
        merged["caches"].update(grant.get("caches", {}))  # validation refuses two paths
        minutes = grant.get("command_minutes")
        if minutes is not None:
            merged["command_minutes"] = max(minutes, merged["command_minutes"] or 0)
    return merged


class BackendNotSet(Exception):
    pass


def build(
    db: Session,
    run: Run,
    task: Task,
    step: dict[str, Any],
    values: dict[str, Any],
    rounds: list[rendering.Round],
    steering: list[records.CarriedMessage],
    written: str | None = None,
    *,
    adapters: Mapping[str, StepAdapter],
    launchers: Mapping[str, Launcher],
    git: Git,
    session_host: SessionHost | None,
    engine: Engine,
) -> dict[str, Any]:
    """The request for an Attempt of the step. Its prompt is the step's own, filled, or the one
    `written` by cdeck, in which nothing is taken for a reference.

    Raises rendering.RenderError if the prompt can't be filled, BackendNotSet if the step's
    Backend has been removed, and RuleViolation if the Task's Worktree can't be used.
    """
    project: Project = get_project(db, task.project_id)
    folder = other_tasks.folder_request(
        db, task, step.get("prompt", "") if written is None else "", values
    )
    # The rounds are added after rendering, so that nothing in them is taken for a reference.
    prompt = (
        (written if written is not None else rendering.render(step.get("prompt", ""), values))
        + rendering.rounds_text(rounds)
        + rendering.steering_text(steering)
    )
    adapter = adapters[agent_of_step(run, step)]
    # The Attempts of a merging step are those of an Agent step with tools.
    has_tools = kind_for(step["type"]).has_tools
    skill = step.get("skill")  # a Model step has none
    if skill:
        prompt = adapter.skill_invocation(skill) + prompt
    backend = _backend(db, step)
    return {
        "format": 1,
        "conversation_id": adapter.new_conversation_id(),
        "prompt": prompt,
        "skill": skill,
        # Where a Session of the Task would run: its Worktree, which a step that changes files
        # always has (see `Runs.launch`).
        "directory": session_directory(git, project, task, None),
        "changes_files": changes_files_of(step),
        "grants": merged_grants(
            step.get("grants_document") or run.workflow, step.get("grants", [])
        ),
        "task_files": _task_files(session_host, engine, task) if has_tools else None,
        **folder,
        "output_schema": settling.filled(
            findings.filled(
                track_changes.offering(
                    step.get("output"),
                    step.get("assess"),
                    kinds.names(project),
                    [area["name"] for area in project.areas],
                ),
                step.get("findings"),
            ),
            step.get("settles"),
        ),
        "limits": {
            **default_limits(agent_of_step(run, step)),
            **step.get("limits", {}),
        },
        # The model chosen at Dispatch never applies to a local Attempt: the Backend's own does.
        "model": backend.model if backend else chosen_model(db, run, step, adapter, launchers),
        "thinking": step.get("thinking"),  # of an Agent step, whatever model was chosen
        "backend": asdict(backend) if backend else None,
        "no_tools": not has_tools,
        "memory_limit": step_memory.limit_bytes(db),
        **request_servers(run, step, has_tools),
    }


def adjust(
    request: dict[str, Any],
    run: Run,
    step: Step,
    definition: dict[str, Any],
    *,
    verify_model: str | None,
    limits: dict[str, Any],
) -> None:
    """Set on a built request what is for this one Attempt: the model of a fallback or of a
    Verify round (`verify_model`), and the `limits` raised or set for it.
    """
    # An Agent step's fallback is all in the definition it is carried out by.
    if local_steps.awaits_fallback(step) and definition["type"] == "model":
        request["model"] = local_steps.fallback_model(run, definition)
    if verify_model is not None:
        request["model"] = verify_model  # over the one chosen at Dispatch too
    request["limits"] = {**request["limits"], **limits}
    if local_steps.request_is_local(request):  # which has no spend or turns to limit
        request["limits"] = {**request["limits"], "usd": None, "turns": None}


def chosen_model(
    db: Session,
    run: Run,
    step: dict[str, Any],
    adapter: StepAdapter,
    launchers: Mapping[str, Launcher],
) -> str | None:
    """The model an Agent step runs with. For an Agent that offers models: the one chosen for
    the Run at Dispatch, if it was chosen for this Agent (a model of another Agent's is
    skipped) and the step doesn't keep its own (`keep_model`), else the step's own `model:` as
    it is named, else the Agent's Default model if it still offers it. For another, only the
    step's own `model:`. Else None, which leaves it to the Agent.
    """
    if not adapter.offers_models:
        return step.get("model")
    agent = agent_of_step(run, step)
    launcher = launchers.get(agent)
    dispatched = run.model if (run.model_agent or files.CLAUDE_CODE) == agent else None
    if keeping_model.keeps_model(step):
        dispatched = None
    chosen = dispatched if dispatched is not None else step.get("model")
    return default_model.resolve(db, agent, launcher, chosen)


def _backend(db: Session, step: dict[str, Any]) -> backends.Backend | None:
    """The local Backend a Model step names, as set now; None for a step on Claude. Raises
    BackendNotSet if it has been removed since the Workflow file was checked.
    """
    name = step.get("backend")
    if name is None:
        return None
    found = next((b for b in backends.list_backends(db) if b.name == name), None)
    if found is None:
        raise BackendNotSet(f"There is no Backend {name!r} in the settings.")
    return found


def _task_files(session_host: SessionHost | None, engine: Engine, task: Task) -> str | None:
    """The directory of the files uploaded for the Task, which its steps may read (ADR-0041);
    None if it has none. It comes from the Task alone, never from what its body says.
    """
    if session_host is None:
        return None
    return session_host.files_directory(owner_of(task, scope_of(engine)))
