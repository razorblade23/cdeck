"""Reading Workflow files and checking them against the schema cdeck publishes (ADR-0014).

Files are read afresh each time they are asked for, and a file that is not valid is returned
with its error: nothing is kept of an earlier version that was. What follows from a text alone is
worked out once for each text; what also looks at settings, other files or paths, at every read.
"""

import ipaddress
import json
import pickle
import posixpath
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import cache, lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match

from cdeck.agents.registry import CLAUDE_CODE_MODELS
from cdeck.board.routing import EFFORTS
from cdeck.data_dir import config_directory
from cdeck.workflows import (
    findings,
    guard_rules,
    keeping_model,
    moved_issue_keys,
    moved_track_key,
    output_keywords,
    overruling,
    settling,
    versions,
)
from cdeck.workflows.step_children import child_lists
from cdeck.workflows.validation_context import ValidationContext

EXTENSIONS = (".yaml", ".yml")  # in order of preference: where both exist, `.yaml` is read

# How many texts what follows from them alone is kept for, well over the files of one machine.
_KEPT_TEXTS = 256

# What a file name without its extension must be to identify a Workflow.
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
NAME_RULE = (  # the same in words
    "before its extension, a file name may use only ASCII letters, digits, `.`, `_` and `-`, and "
    "must start with a letter or digit."
)

REFERENCE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
# The references that stand for local context cdeck fills in (workflows/context.py), not for a
# Step's field. They have no dot, so none can be a `<step>.<field>`.
CONTEXT_REFERENCES = (
    *("open_issues", "files", "commits", "glossary", "kinds", "areas", "history"),
    "parallel_work",
    "open_tasks",
    "your_words",
    "tasks_folder",
    "blocked_by",
)
# The references that only the `prompt` of an Agent step may name (ADR-0089).
AGENT_PROMPT_REFERENCES = ("tasks_folder", "blocked_by")
# `{{ task }}` is the Task's text; `{{ issue }}` is another name for it.
TASK_REFERENCES = ("task", "issue")
_STEP_REFERENCE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*)\.([A-Za-z_][A-Za-z0-9_]*)$")
# What a Join step's `outcome` is: every Child Run Completed, or any of them Cancelled.
JOIN_OUTCOMES = ("completed", "some_cancelled")
# The text of a Step a `{{ ... }}` may stand in; Labels are literal and `output` is a schema.
TEXT_FIELDS = ("prompt", "message", "comment", "note")


class _Loader(yaml.SafeLoader):
    """YAML where only `true` and `false` are booleans, as in YAML 1.2, so that the answers `no`
    and `yes`, or a Project called `off`, are the text they look like.
    """


_Loader.yaml_implicit_resolvers = {
    first: [(tag, pattern) for tag, pattern in resolvers if tag != "tag:yaml.org,2002:bool"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false|True|False|TRUE|FALSE)$"), list("tTfF")
)


# A place in the document: keys of mappings and indexes of lists, from the top.
_Path = tuple[Any, ...]


@dataclass(frozen=True)
class Location:
    """What of a file an error is about, for an editor to show it there."""

    # The Step, as its index in `steps` and then, for each Condition or Repeat on the way, the
    # branch (the place of the case among `cases`, "otherwise", or "steps" for a Repeat's body) and
    # the index in it. None for no Step.
    step: tuple[int | str, ...] | None
    # The field, from the Step or else from the top of the file; empty for the whole of it. Under
    # `cases`, a case is given as its place among them.
    field: tuple[int | str, ...]


@dataclass(frozen=True)
class _Problem:
    message: str
    path: _Path  # what it is about


@dataclass(frozen=True)
class WorkflowFile:
    """One file of the Workflows directory as it was read, valid or not."""

    id: str  # the file name without `.yaml` or `.yml`, which is what identifies the Workflow
    name: str
    description: str | None
    # The Projects the file names, or None where it could not be read as a list of names.
    projects: tuple[str, ...] | None
    error: str | None
    # What the Workflow needs of the Task it runs on, which only a valid file can say.
    has_issue_step: bool = False
    changes_files: bool = False
    # The Backends its Model steps name, in order of first use; none where all run on Claude.
    backends: tuple[str, ...] = ()
    # The label of the file's Trigger, if it has one, and whether it is switched on (ADR-0018).
    trigger_label: str | None = None
    trigger_enabled: bool = True
    document: dict[str, Any] | None = field(default=None, compare=False)
    # What the error is about, where that can be told.
    location: Location | None = field(default=None, compare=False)
    # The name of the file it was read from, extension and all; None for text checked on its own.
    file_name: str | None = field(default=None, compare=False)

    def names_project(self, project_name: str) -> bool:
        """Whether the Workflow is for this Project, or cannot say whom it is for."""
        return self.projects is None or project_name in self.projects


def workflows_directory() -> Path:
    return config_directory() / "workflows"


@cache
def schema() -> dict[str, Any]:
    """The JSON Schema every Workflow file is checked against, as cdeck publishes it."""
    from cdeck.workflows.step_kinds.kind import GROUPS
    from cdeck.workflows.step_kinds.registry import kinds  # here: the kinds import this module

    found = json.loads((Path(__file__).parent / "schema.json").read_text())
    found["x-groups"] = list(GROUPS)  # the order the editor lists the kinds' groups in
    for kind_type, kind in kinds().items():
        if kind_type in found["$defs"]:  # the Blockers step is cdeck's own, not in the schema
            found["$defs"][kind_type]["x-group"] = kind.group
    return found


def read_all(context: ValidationContext) -> list[WorkflowFile]:
    """Every Workflow file, in order of file name, read now."""
    ordered = sorted(listed_paths().values(), key=lambda p: p.name)
    return [read_path(p, context) for p in ordered]


def listed_paths() -> dict[str, Path]:
    """The path of every Workflow file there is to list, by the id it is listed under, which for a
    badly named file is one `read` refuses.
    """
    directory = workflows_directory()
    if not directory.is_dir():
        return {}
    paths: dict[str, Path] = {}
    for extension in EXTENSIONS:  # `.yaml` first, so that it wins over a `.yml` of the same id
        for p in directory.glob(f"*{extension}"):
            if p.is_file() and not p.name.startswith("."):
                paths.setdefault(p.name.removesuffix(extension), p)
    return paths


def read(file_id: str, context: ValidationContext) -> WorkflowFile | None:
    """The Workflow file with this id, read now, or None where there is none."""
    if not _ID.fullmatch(file_id):
        return None
    for extension in EXTENSIONS:
        path = workflows_directory() / f"{file_id}{extension}"
        if path.is_file():
            return read_path(path, context)
    return None


def read_path(path: Path, context: ValidationContext) -> WorkflowFile:
    file_id = path.stem
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        found = _invalid(file_id, None, name_problem_of(file_id) or _unreadable(_first_line(error)))
    else:
        found = check(file_id, text, context)
    return replace(found, file_name=path.name)


def compose(text: str) -> yaml.Node | None:
    """The tree of a file's text, saying where in the text each part stands."""
    return yaml.compose(text, Loader=_Loader)


def check(file_id: str, text: str, context: ValidationContext) -> WorkflowFile:
    """What the file with this id would be if it held this text, whose newlines are `\\n`."""
    # Told before anything wrong with the content, as a renaming is needed whatever it holds.
    name_problem = name_problem_of(file_id)
    document, problem = load(text)
    if problem is not None:
        return _invalid(file_id, None, name_problem or problem)
    if not isinstance(document, dict):
        problem = "The file must be a mapping with `version`, `projects` and `steps`."
        return _invalid(file_id, None, name_problem or problem)

    if name_problem:
        return _invalid(file_id, document, name_problem)
    if problem := _text_problem(text) or _meaning_problem(file_id, document, context):
        return _invalid(file_id, document, problem.message, _locate(document, problem.path))
    return WorkflowFile(
        id=file_id,
        name=document.get("name") or file_id,
        description=document.get("description"),
        projects=tuple(document["projects"]),
        error=None,
        has_issue_step=_has_issue_step(document["steps"]),
        changes_files=_changes_files(document["steps"]),
        backends=_backends(document["steps"]),
        trigger_label=document.get("trigger", {}).get("label"),
        trigger_enabled=document.get("trigger", {}).get("enabled", True),
        document=document,
    )


def load(text: str) -> tuple[Any, str | None]:
    """What the text holds as cdeck reads YAML, whether or not it makes a Workflow, and why it
    can't be read where it can't. Each call gets a document of its own.
    """
    held, problem = _parsed(text)
    return None if held is None else pickle.loads(held), problem


@lru_cache(maxsize=_KEPT_TEXTS)
def _parsed(text: str) -> tuple[bytes | None, str | None]:
    """`load`, with the document pickled, so that what is kept is nothing a caller can change."""
    try:
        document = yaml.load(text, Loader=_Loader)
        if _contains_itself(document, set(), set()):
            raise ValueError("a value contains itself, through an anchor.")
    except RecursionError:
        return None, _unreadable("it is nested too deeply.")
    # Beyond `YAMLError`, the loader lets through whatever making a value raises, such as the
    # `ValueError` of an impossible date.
    except Exception as error:
        return None, _unreadable(_first_line(error))
    return pickle.dumps(document), None


@lru_cache(maxsize=_KEPT_TEXTS)
def _text_problem(text: str) -> _Problem | None:
    """What is wrong with the mapping the text holds, as far as the text alone tells."""
    document, _ = load(text)
    return _moved_problem(document) or _version_problem(document) or _schema_problem(document)


def name_in(document: Any) -> str | None:
    """The `name:` of what a file holds, where it is text to show."""
    name = document.get("name") if isinstance(document, dict) else None
    return name if isinstance(name, str) and name else None


def _invalid(
    file_id: str, document: dict | None, error: str, location: Location | None = None
) -> WorkflowFile:
    name, description, projects = file_id, None, None
    if document is not None:
        name = name_in(document) or file_id
        if isinstance(document.get("description"), str):
            description = document["description"]
        listed = document.get("projects")
        if isinstance(listed, list) and listed and all(isinstance(p, str) for p in listed):
            projects = tuple(listed)
    return WorkflowFile(file_id, name, description, projects, error, location=location)


def _locate(document: dict, path: _Path) -> Location:
    """The Step and field at a place in the document."""
    step: list[int | str] = []
    node: Any = document
    rest = path
    if len(path) > 1 and path[0] == "steps" and isinstance(path[1], int):
        step, node, rest = [path[1]], document["steps"][path[1]], path[2:]
    # Down through the branches, for as long as the path goes into a Step of one.
    while step and rest and rest[0] in ("cases", "otherwise", "steps"):
        if rest[0] == "steps":
            # A Repeat's body is its one branch, named "steps".
            if not (node.get("type") == "repeat" and len(rest) > 1 and isinstance(rest[1], int)):
                break
            if not isinstance(node.get("steps"), list):
                break
            step += ["steps", rest[1]]
            node, rest = node["steps"][rest[1]], rest[2:]
            continue
        if rest[0] == "otherwise":
            branch, key, inside = "otherwise", "otherwise", rest[1:]
            holder = node
        elif len(rest) > 1 and isinstance(node.get("cases"), dict):
            branch, key, inside = list(node["cases"]).index(rest[1]), rest[1], rest[2:]
            holder = node["cases"]
        else:
            break
        if not (inside and isinstance(inside[0], int) and isinstance(holder.get(key), list)):
            if rest[0] == "cases":
                rest = ("cases", branch, *inside)
            break
        step += [branch, inside[0]]
        node, rest = holder[key][inside[0]], inside[1:]
    return Location(
        tuple(step) if step else None,
        # A key may be any scalar of YAML; `bool` is an `int`, but is no index.
        tuple(part if type(part) in (int, str) else _enum_text(part) for part in rest),
    )


def name_problem_of(file_id: str) -> str | None:
    """What is wrong with the file name, which `read` must accept for the file to be usable."""
    if _ID.fullmatch(file_id):
        return None
    return f"Rename the file: {NAME_RULE}"


def _first_line(error: Exception) -> str:
    return " ".join(str(error).split())


def _unreadable(why: str) -> str:
    return f"The file can't be read as YAML: {why}"


def _contains_itself(value: Any, holders: set[int], seen: set[int]) -> bool:
    """Whether a mapping or list is somewhere inside itself, as an alias can make it. `holders`
    are those around `value`; `seen` those already looked through, which aliases share.
    """
    if not isinstance(value, dict | list) or id(value) in seen:
        return False
    if id(value) in holders:
        return True
    holders.add(id(value))
    items = value.values() if isinstance(value, dict) else value
    found = any(_contains_itself(item, holders, seen) for item in items)
    holders.remove(id(value))
    seen.add(id(value))
    return found


def _moved_problem(document: dict) -> _Problem | None:
    """An Issue step that still has what a Task step does now, told before the schema, which would
    only say that the key is not allowed.
    """
    found = moved_issue_keys.first_in(document.get("steps")) or moved_track_key.first_in(
        document.get("steps")
    )
    return None if found is None else _Problem(*found)


def _version_problem(document: dict) -> _Problem | None:
    """What the file uses that its own version doesn't have, told before the schema."""
    found = versions.refusal_in(document)
    return None if found is None else _Problem(*found)


def _version_meaning_problem(document: dict) -> _Problem | None:
    """What is wrong with the file by the rules its own version adds (a Repeat step's)."""
    found = versions.problem_in(document)
    return None if found is None else _Problem(*found)


def _schema_problem(document: dict) -> _Problem | None:
    """What is wrong with the file by the schema, in the one error that matters most."""
    error = best_match(Draft202012Validator(schema()).iter_errors(document))
    if error is None:
        return None
    message, path = error.message, tuple(error.absolute_path)
    # A Step's own, not a case or a Grant of that name.
    of_step = len(path) > 1 and isinstance(path[-2], int)
    if error.instance is None and of_step and path[-1] == "resolve":
        message = (
            "it is empty, which says neither yes nor no. Write `resolve: {}` to let an Agent "
            "resolve Conflicts, or take it out."
        )
    if error.instance is None and of_step and path[-1] == "fix_checks":
        message = (
            "it is empty, which says neither yes nor no. Write `fix_checks: {}` to let an Agent "
            "fix failed checks, or take it out."
        )
    # An Agent step's own, or that of the `resolve` of a Merge step.
    in_resolve = len(path) > 2 and path[-2] == "resolve" and isinstance(path[-3], int)
    if error.instance is None and (of_step or in_resolve) and path[-1] == "verify":
        message = "it is empty, which names no commands. Write them, or take `verify:` out."
    if error.validator == "anyOf" and all(e.validator == "required" for e in error.context):
        names = ", ".join(repr(e.message.split("'")[1]) for e in error.context)
        message = f"One of {names} is required."
    where = _where(path)
    if error.validator == "required":  # about the field that isn't there
        path += tuple(
            name
            for name in error.validator_value
            if error.message == f"{name!r} is a required property"
        )
    return _Problem(f"{where}: {message}" if where else message, path)


def _where(path: Iterator | Any) -> str:
    text = ""
    for part in path:
        text += f"[{part}]" if isinstance(part, int) else f".{part}" if text else str(part)
    return text


def _meaning_problem(file_id: str, document: dict, context: ValidationContext) -> _Problem | None:
    """What is wrong with a file that the schema allows: names that don't resolve, and paths that
    no Step may be given.
    """
    unknown = [p for p in document["projects"] if p not in context.project_names]
    if unknown:
        return _Problem(
            "`projects` names "
            + ", ".join(f"{p!r}" for p in unknown)
            + ", which is not a Project.",
            ("projects", document["projects"].index(unknown[0])),
        )
    steps = list(_placed(document["steps"], ("steps",)))
    ids: set[str] = set()
    for path, step in steps:
        if step["id"] in ids:
            return _Problem(f"Step id {step['id']!r} is used more than once.", (*path, "id"))
        ids.add(step["id"])
    for path, step in steps:
        if step["type"] != "gate":
            continue
        seen: set[str] = set()
        for index, name in enumerate(answer_names(step)):
            if name in seen:
                return _Problem(
                    f"Step {step['id']!r}: the answer {name!r} is listed more than once.",
                    (*path, "answers", index),
                )
            seen.add(name)
    grants = document.get("grants", {})
    agent_settings = list(_placed_agent_settings(steps))
    for path, step, settings in agent_settings:
        for index, name in enumerate(settings.get("grants", [])):
            if name not in grants:
                return _Problem(
                    f"Step {step['id']!r} uses grants {name!r}, which the file doesn't define.",
                    (*path, "grants", index),
                )
    # Every Grant, whether a Step uses it or not.
    for name, grant in grants.items():
        for index, domain in enumerate(grant.get("domains", [])):
            if not _domain_is_valid(domain):
                return _Problem(
                    f"Grant {name!r} names the domain {domain!r}: one with a colon must be an "
                    "IP:port, such as 172.18.0.5:8080.",
                    ("grants", name, "domains", index),
                )
    if problem := _caches_problem(grants, agent_settings):
        return problem
    if (refused := context.read_paths.refused_grant(grants, grants)) is not None:
        return _Problem(refused.message, ("grants", refused.grant, "read", refused.index))
    if problem := _mcp_server_problem(document, steps):
        return problem
    for path, step in steps:
        for key in ("add", "remove"):
            for index, label in enumerate(step.get(key, [])):
                if REFERENCE.search(label):
                    return _Problem(
                        f"Step {step['id']!r} names the label {label!r}: labels are literal.",
                        (*path, key, index),
                    )
        for index, label in enumerate(step.get("create", {}).get("add", [])):
            if REFERENCE.search(label):
                return _Problem(
                    f"Step {step['id']!r} names the label {label!r}: labels are literal.",
                    (*path, "create", "add", index),
                )
    # The schema says nothing of these two, which what follows reads.
    for path, step in steps:
        output = step.get("output", {})
        if not isinstance(output.get("properties", {}), dict):
            return _Problem(
                f"Step {step['id']!r}: `output.properties` must be a mapping.",
                (*path, "output", "properties"),
            )
        if not isinstance(output.get("required", []), list):
            return _Problem(
                f"Step {step['id']!r}: `output.required` must be a list.",
                (*path, "output", "required"),
            )
        if problem := _output_keyword_problem(step, path):
            return problem
        if "findings" in step and (found := findings.file_problem(step)):
            return _Problem(found[0], (*path, *found[1]))
    if found := settling.file_problem(steps):
        return _Problem(*found)
    if found := overruling.file_problem(steps):
        return _Problem(*found)
    for path, step, settings in agent_settings:
        if problem := _agent_problem(document, step["id"], settings, path):
            return problem
    for path, step, settings in agent_settings:
        if "fallback" in settings and (
            problem := _fallback_problem(document, step["id"], settings, path)
        ):
            return problem
    for path, step, settings in agent_settings:
        if "verify" in settings and (
            problem := _verify_problem(document, step["id"], settings, path)
        ):
            return problem
    for path, step in steps:
        if "backend" in step and step["backend"] not in context.backend_names:
            return _Problem(
                f"Step {step['id']!r}: `backend` names {step['backend']!r}, which is not a Backend"
                " set in Settings. A Model step that names none runs on Claude.",
                (*path, "backend"),
            )
    for path, step in steps:
        if problem := keeping_model.missing_model(step):
            return _Problem(problem, (*path, "keep_model"))
    for path, step in steps:
        if "ask" in step and (problem := _ask_problem(step, path)) is not None:
            return problem
    for path, step in steps:
        if "pull_request" in step and (problem := _pull_request_problem(step, path)):
            return problem
    for path, step in steps:
        if "assess" in step and (problem := _assess_problem(step, path, context, document)):
            return problem
    if problem := _version_meaning_problem(document):
        return problem
    agents = frozenset(step["id"] for _, step in steps if step["type"] in ("agent", "model"))
    if problem := _reference_problem(document["steps"], ("steps",), {}, agents):
        return problem
    for path, step in steps:
        if "create" in step and (problem := _gate_problem(document["steps"], step, path)):
            return problem
    for path, step in steps:
        if step["type"] == "delegate" and (
            problem := _delegate_problem(file_id, document["steps"], step, path)
        ):
            return problem
        if step["type"] == "join" and (problem := _join_problem(document["steps"], step, path)):
            return problem
        if step["type"] == "combine" and (
            problem := _combine_problem(document["steps"], step, path)
        ):
            return problem
        if step["type"] == "merge" and (problem := _merge_problem(document["steps"], step, path)):
            return problem
        if step["type"] == "merge":
            from cdeck.workflows import verdict_rules  # here: it reads this module

            if found := verdict_rules.problem(document["steps"], step, path):
                return _Problem(*found)
    return None


_CACHE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Names a `caches` entry may not set, in upper case: they decide what code runs, or cdeck, the
# Agent or the Sandbox rely on them. What they point at the Agent could write, and a program
# outside its inner sandbox would load it.
_REFUSED_CACHE_NAMES = frozenset(
    [
        "PATH",
        "HOME",
        "USER",
        "LANG",
        "TMPDIR",
        "ENV",
        "BASH_ENV",
        "SHELL",
        "ZDOTDIR",
        "GCONV_PATH",
        "LOCPATH",
        "PAGER",
        "EDITOR",
        "VISUAL",
        "MCP_TIMEOUT",
        "NPM_CONFIG_CACHE",
    ]
)
_REFUSED_CACHE_PREFIXES = (
    "LD_",
    "DYLD_",
    "XDG_",
    "BASH_",
    "GIT_",
    "NODE_",
    "OPENSSL_",
    "RIPGREP_",
    "PERL5",
    "RUBY",
    "PYTHON",
    "CLAUDE_",
    "ANTHROPIC_",
    "CODEX_",
    "OPENAI_",
    "CDECK_",
)


def _output_keyword_problem(step: dict, path: _Path) -> _Problem | None:
    """A key in the Step's `output` schema that is no keyword of JSON Schema, at any depth."""
    found = output_keywords.unknown(step.get("output"))
    if found is None:
        return None
    (*holder, key), value = found
    message = (
        f"Step {step['id']!r}: `{_where(('output', *holder))}` has `{_enum_text(key)}`, which is "
        "not a JSON Schema keyword."
    )
    if value is None:
        message += (
            " An unquoted comma in a one-line mapping can cause this: put the text in quotes."
        )
    return _Problem(message, (*path, "output", *holder, key))


def _cache_entry_problem(name: str, path: str) -> str | None:
    """What is wrong with one entry of a Grant's `caches`, in words that follow its name."""
    if not isinstance(name, str) or not _CACHE_NAME.fullmatch(name):
        return (
            "is no variable name: one has only letters, digits and `_`, and does not start "
            "with a digit."
        )
    folded = name.upper()
    if (
        folded in _REFUSED_CACHE_NAMES
        or folded.startswith(_REFUSED_CACHE_PREFIXES)
        or folded.endswith("_PROXY")  # those `srt` and programs read, `GRPC_PROXY` among them
    ):
        return "may not be set by a Grant: cdeck or a program of the step relies on it."
    if (
        not path
        or path.startswith("/")
        or ".." in path.split("/")
        or any(part in path for part in ("~", "$", "{{", "}}", "\0"))
    ):
        return (
            f"has the path {path!r}: it must be a relative path inside the step's cache, with no "
            "`..`, `~`, `$` or `{{ }}`."
        )
    return None


def _caches_problem(
    grants: dict, agent_settings: list[tuple[_Path, dict, dict]]
) -> _Problem | None:
    """What is wrong with the `caches` of the file's Grants, each alone and those of one Step."""
    # Every Grant, whether a Step uses it or not.
    for grant_name, grant in grants.items():
        for name, path in grant.get("caches", {}).items():
            if problem := _cache_entry_problem(name, path):
                return _Problem(
                    f"Grant {grant_name!r}: the `caches` entry {name!r} {problem}",
                    ("grants", grant_name, "caches", name),
                )
    for path, step, settings in agent_settings:
        given: dict[str, tuple[str, str]] = {}  # each variable's first Grant, and its path
        for index, grant_name in enumerate(settings.get("grants", [])):
            for name, where in grants[grant_name].get("caches", {}).items():
                first, earlier = given.setdefault(name, (grant_name, where))
                if posixpath.normpath(earlier) != posixpath.normpath(where):
                    return _Problem(
                        f"Step {step['id']!r}: Grants {first!r} and {grant_name!r} give the "
                        f"`caches` entry {name!r} different paths, {earlier!r} and {where!r}.",
                        (*path, "grants", index),
                    )
    return None


def _mcp_server_problem(document: dict, steps: list[tuple[_Path, dict]]) -> _Problem | None:
    """What is wrong with the `mcp_servers` of the file and of its Agent steps (ADR-0058)."""
    grants = document.get("grants", {})
    servers = document.get("mcp_servers", {})
    for server, block in servers.items():
        for index, name in enumerate(block.get("grants", [])):
            where = ("mcp_servers", server, "grants", index)
            if name not in grants:
                return _Problem(
                    f"MCP server {server!r} uses grants {name!r}, which the file doesn't define.",
                    where,
                )
            if caches := grants[name].get("caches"):
                return _Problem(
                    f"MCP server {server!r}: Grant {name!r} gives the `caches` entry "
                    f"{next(iter(caches))!r}, which means nothing for a server: it has `env` and "
                    "a private home. Only `domains`, `read` and `unix_sockets` do.",
                    where,
                )
            for key in ("web_tools", "command_minutes"):
                if grants[name].get(key) is not None and grants[name].get(key) is not False:
                    return _Problem(
                        f"MCP server {server!r}: Grant {name!r} gives `{key}`, which means "
                        "nothing for a server: only `domains`, `read` and `unix_sockets` do.",
                        where,
                    )
    for path, step in steps:
        for index, name in enumerate(step.get("mcp_servers", [])):
            if name not in servers:
                return _Problem(
                    f"Step {step['id']!r} uses the MCP server {name!r}, which the file "
                    "doesn't define.",
                    (*path, "mcp_servers", index),
                )
    return None


CLAUDE_CODE = "claude-code"
CODEX = "codex"
_AGENT_NAMES = {CLAUDE_CODE: "Claude Code", CODEX: "Codex"}
# The limits each Agent refuses: Claude Code reports spend and turns, Codex tokens only.
_REFUSED_LIMITS = {CLAUDE_CODE: ("tokens",), CODEX: ("usd", "turns")}
# Every limit a step may be given, in the order a form lists them.
LimitName = Literal["minutes", "usd", "turns", "tokens"]
LIMITS: tuple[LimitName, ...] = ("minutes", "usd", "turns", "tokens")


def limits_taken(agent: str) -> tuple[LimitName, ...]:
    """The names of the limits the Agent takes: all but those `refused_limit` refuses."""
    return tuple(name for name in LIMITS if name not in _REFUSED_LIMITS[agent])


_SETTINGS_KEYS = {
    "combine": ("resolve",),
    "delegate": ("resolve",),
    "merge": ("resolve", "fix_checks"),
}


def agent_settings(step: dict) -> list[tuple[str | None, dict]]:
    """What says how a Step's Agents work (their `agent`, `model`, `grants` and `limits`), each
    with the key it stands at: an Agent step itself (no key), the `resolve` of a Combine or
    Delegate step that has one (ADR-0038), and the `resolve` (ADR-0068) and `fix_checks`
    (ADR-0048) of a Merge step. Empty for a Step that no Agent works on.
    """
    if step["type"] == "agent":
        return [(None, step)]
    return [(key, step[key]) for key in _SETTINGS_KEYS.get(step["type"], ()) if key in step]


def agent_of(document: dict, settings: dict) -> str:
    """The key of the Agent that some `agent_settings` are for: their own `agent`, else the file's,
    else Claude Code. Absent never means the user's default Agent (ADR-0030).
    """
    return settings.get("agent") or document.get("agent") or CLAUDE_CODE


def agents_used(document: dict) -> list[str]:
    """The keys of the Agents a valid Workflow may put to work, in order of first use."""
    found = (s for step in walk(document["steps"]) for _, s in agent_settings(step))
    return list(dict.fromkeys(agent_of(document, s) for s in found))


def _placed_agent_settings(
    steps: list[tuple[_Path, dict]],
) -> Iterator[tuple[_Path, dict, dict]]:
    """The `agent_settings` of the Steps that have them, each with its own place and its Step."""
    for path, step in steps:
        for key, settings in agent_settings(step):
            yield (path if key is None else (*path, key)), step, settings


def agent_name(agent: str) -> str:
    """How a message names the Agent of this key."""
    return _AGENT_NAMES[agent]


def refused_limit(agent: str, limits: dict[str, Any]) -> str | None:
    """The first of `limits` the Agent takes none of, in words; None where it takes all."""
    for limit in _REFUSED_LIMITS[agent]:
        if limit in limits:
            return f"{_AGENT_NAMES[agent]} takes no `{limit}` limit."
    return None


def _domain_is_valid(domain: str) -> bool:
    """Whether a `domains` entry is a name, or, if it has a colon, an IPv4 address with a port."""
    if ":" not in domain:
        return True
    address, _, port = domain.partition(":")
    try:
        ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return port.isascii() and port.isdigit() and 1 <= int(port) <= 65535


def _agent_problem(document: dict, step_id: str, settings: dict, path: _Path) -> _Problem | None:
    """What a Step's `agent_settings`, at this place, ask of its Agent that it doesn't have."""
    agent = agent_of(document, settings)
    name = _AGENT_NAMES[agent]
    for limit in _REFUSED_LIMITS[agent]:
        if limit in settings.get("limits", {}):
            return _Problem(
                f"Step {step_id!r}: {name} takes no `{limit}` limit.",
                (*path, "limits", limit),
            )
    if agent == CODEX:
        grants = document.get("grants", {})
        for index, grant in enumerate(settings.get("grants", [])):
            if grants.get(grant, {}).get("unix_sockets"):
                return _Problem(
                    f"Step {step_id!r}: Grant {grant!r} gives `unix_sockets`, which a Codex "
                    "step can't be granted: its sandbox blocks every socket.",
                    (*path, "grants", index),
                )
            if grants.get(grant, {}).get("command_minutes") is not None:
                return _Problem(
                    f"Step {step_id!r}: Grant {grant!r} gives `command_minutes`, which Codex "
                    "has no counterpart of: limit the step with `limits: {minutes: ...}` instead.",
                    (*path, "grants", index),
                )
    return None


def _fallback_problem(document: dict, step_id: str, settings: dict, path: _Path) -> _Problem | None:
    """What is wrong with the `fallback` of an Agent step: its Agent must be another than the
    step's, take its limits and be grantable every Grant of the step.
    """
    fallback = settings["fallback"]
    agent = fallback["agent"]
    if agent == agent_of(document, settings):
        return _Problem(
            f"Step {step_id!r}: `fallback` names {_AGENT_NAMES[agent]}, which the step already "
            "runs on: a Plan limit belongs to an Agent, so name the other one.",
            (*path, "fallback", "agent"),
        )
    as_fallback = {**fallback, "grants": settings.get("grants", [])}
    if (problem := _agent_problem(document, step_id, as_fallback, path)) is None:
        return None
    # A limit is one of the `fallback`'s own; a Grant is the step's.
    where = problem.path
    if where[len(path)] == "limits":
        where = (*path, "fallback", *where[len(path) :])
    return _Problem(f"{problem.message} (This is for its `fallback`.)", where)


@dataclass(frozen=True)
class VerifyCommand:
    run: str
    dir: str  # relative to the Worktree's root


@dataclass(frozen=True)
class Verify:
    """A `verify:` block with its defaults filled in."""

    commands: tuple[VerifyCommand, ...]
    rounds: int
    minutes: int
    model: str | None  # None for the step's model


def verify_of(step: dict) -> Verify | None:
    """The `verify:` of a Step of a valid Workflow, or None where it has none."""
    if (block := step.get("verify")) is None:
        return None
    return Verify(
        commands=tuple(VerifyCommand(c["run"], c.get("dir", ".")) for c in block["commands"]),
        rounds=block.get("rounds", 2),
        minutes=block.get("minutes", 10),
        model=block.get("model"),
    )


def _verify_problem(document: dict, step_id: str, settings: dict, path: _Path) -> _Problem | None:
    """What is wrong, that the schema can't say, with the `verify:` of an Agent step or of a Merge
    step's `resolve`: the `agent_settings` at this place.
    """
    at = (*path, "verify")
    if not settings.get("changes_files", True):
        return _Problem(
            f"Step {step_id!r}: `verify` is only for an Agent step that changes files, and "
            "this one has `changes_files: false`.",
            at,
        )
    block = settings["verify"]
    for index, command in enumerate(block["commands"]):
        directory = PurePosixPath(command.get("dir", "."))
        depth = 0
        for part in directory.parts:
            depth += -1 if part == ".." else 1
            if depth < 0:
                break
        if directory.is_absolute() or depth < 0:
            return _Problem(
                f"Step {step_id!r}: `verify` has the `dir` {str(command['dir'])!r}, which must "
                "be a path relative to the Worktree's root that doesn't leave it.",
                (*at, "commands", index, "dir"),
            )
    if (model := block.get("model")) is not None:
        agent = agent_of(document, settings)
        claude_models = {choice.id for choice in CLAUDE_CODE_MODELS}
        # Codex's list is asked of Codex and changes, so a file is not checked against it
        # (ADR-0033): only a Claude model is certain not to be on it.
        if (model not in claude_models) if agent == CLAUDE_CODE else (model in claude_models):
            return _Problem(
                f"Step {step_id!r}: {_AGENT_NAMES[agent]} offers no model {model!r}, which "
                "`verify.model` names.",
                (*at, "model"),
            )
    return None


def answer_names(gate: dict) -> list[str]:
    """The names of the Answers a Gate offers, whether its `answers` are names or objects."""
    return [a if isinstance(a, str) else a["answer"] for a in gate["answers"]]


def answer_does(gate: dict) -> dict[str, str]:
    """What the file says each Answer of a Gate does, for those that say."""
    return {
        a["answer"]: a["does"] for a in gate["answers"] if isinstance(a, dict) and a.get("does")
    }


def walk(steps: list[dict]) -> Iterator[dict]:
    """Every Step of the tree, a Condition before the Steps of its branches."""
    return (step for _, step in _placed(steps, ()))


def _placed(steps: list[dict], at: _Path) -> Iterator[tuple[_Path, dict]]:
    """The Steps of `walk` over the list at this place, each with its own place."""
    for index, step in enumerate(steps):
        path = (*at, index)
        yield path, step
        for inside, branch in _branches(step, path):
            yield from _placed(branch, inside)


def _branches(step: dict, path: _Path) -> Iterator[tuple[_Path, list[dict]]]:
    """The lists of Steps a Step holds at this place, each with its own: a Condition's cases and
    `otherwise`, a Repeat's `steps`.
    """
    for inside, branch in child_lists(step):
        yield (*path, *inside), branch


def _reference_problem(
    steps: list[dict], at: _Path, known: dict[str, dict[str, Any]], agents: frozenset[str]
) -> _Problem | None:
    """What is wrong with how Steps name values: a value may be named only once a Step certain to
    have run has made it.

    `known` maps a Step id to its fields, each to the schema of the field or None where it has
    none to give. `agents` are the ids of the Agent steps of the file.
    """
    known = dict(known)
    for index, step in enumerate(steps):
        path = (*at, index)
        if "create" in step and (problem := _create_problem(step, path, known, agents)):
            return problem
        for name, text in _texts(step):
            for match in REFERENCE.finditer(text):
                if (
                    problem := _check_reference(
                        match.group(1).strip(), step["id"], known, name, step["type"]
                    )
                ) is not None:
                    return _Problem(problem, (*path, name))
        if step["type"] == "condition":
            if problem := _check_condition(step, path, known):
                return problem
            for inside, branch in _branches(step, path):
                if problem := _reference_problem(branch, inside, known, agents):
                    return problem
        elif step["type"] == "repeat":
            from cdeck.workflows import repeat_rules  # here: it reads this module

            if problem := repeat_rules.reference_problem(step, path, known, agents):
                return problem
        elif step["type"] in ("agent", "model"):
            known[step["id"]] = _output_fields(step)
        elif step["type"] == "gate":
            known[step["id"]] = {"answer": {"enum": answer_names(step)}, "note": {}}
        elif step["type"] == "join":
            known[step["id"]] = {"outcome": {"enum": list(JOIN_OUTCOMES)}, "summaries": {}}
        elif step["type"] == "combine":
            known[step["id"]] = {
                name: {} for name in ("combined", "left_out", "branch", "tip", "resolved")
            }
        elif step["type"] == "merge":
            known[step["id"]] = {
                name: {}
                for name in ("pull_request", "head", "merge_commit", "method", "fixes", "resolved")
            }
        if "guard" in step and (problem := _guard_problem(step, path, known)) is not None:
            return problem
        # A step that writes the description may fail and let the Run go on, so only its own
        # Guard may name its fields.
        if "pull_request" in step:
            known.pop(step["id"], None)
    return None


def _guard_problem(step: dict, path: _Path, known: dict[str, dict[str, Any]]) -> _Problem | None:
    """What is wrong with the Guard of a Step (ADR-0063), `known` being what its output and the
    Steps before it give.
    """
    fields = guard_rules.fields_of(step, known)
    found = guard_rules.problem(step, path, fields, _enum_text)
    if found is None:
        references = [m.group(1).strip() for m in REFERENCE.finditer(step["guard"]["otherwise"])]
        found = guard_rules.reference_problem(
            step, path, references, lambda reference: _check_reference(reference, step["id"], known)
        )
    return None if found is None else _Problem(*found)


def _create_problem(
    step: dict, path: _Path, known: dict[str, dict[str, Any]], agents: frozenset[str]
) -> _Problem | None:
    """What is wrong with the `from` of a creating Task step: it must name a required array field
    of an Agent step certain to have run before it.
    """
    source = step["create"]["from"]
    step_id, field_name = source.split(".", 1)
    schema_of_field = known.get(step_id, {}).get(field_name, {})
    if (
        step_id not in agents
        or not schema_of_field.get("_required")
        or schema_of_field.get("type") != "array"
    ):
        return _Problem(
            f"Step {step['id']!r}: `create.from` names {source!r}, which must be a required "
            "array field (`type: array`) of the `output` of an Agent step before it.",
            (*path, "create", "from"),
        )
    return None


def _gate_problem(steps: list[dict], step: dict, path: _Path) -> _Problem | None:
    """What is wrong with the Gates before a creating step: one must lie on every path from the
    Agent step its list comes from, so that a list nobody saw is never made into Tasks.
    """
    source = step["create"]["from"].split(".", 1)[0]
    arrivals: set[str] = set()
    _follow(steps, {"before"}, source, step["id"], arrivals)
    if "open" not in arrivals:
        return None
    return _Problem(
        f"Step {step['id']!r} creates from {step['create']['from']!r}, but a path from "
        f"Step {source!r} reaches it with no Gate in between. A Gate must lie on every path, so "
        "that the list is seen before it is written.",
        (*path, "create", "from"),
    )


def _delegate_problem(file_id: str, steps: list[dict], step: dict, path: _Path) -> _Problem | None:
    """What is wrong with a Delegate step: it must name a creating Task step certain to have run
    before it, the Gate that approves that step's list, and a Workflow with no Delegate step.
    """
    certain = _certain_before(steps, step["id"], set()) or set()
    by_id = {s["id"]: s for s in walk(steps)}
    creating = by_id.get(step["tasks"])
    if creating is not None and "when" in creating:
        return _Problem(
            f"Step {step['id']!r}: `tasks` names {step['tasks']!r}, which has `when` and so isn't "
            "certain to run.",
            (*path, "tasks"),
        )
    if creating is None or "create" not in creating or creating["id"] not in certain:
        return _Problem(
            f"Step {step['id']!r}: `tasks` names {step['tasks']!r}, which must be a Task step "
            "with `create` that comes before it.",
            (*path, "tasks"),
        )
    gate = by_id.get(step["approved_by"])
    source = creating["create"]["from"].split(".", 1)[0]
    if gate is not None and "when" in gate:
        return _Problem(
            f"Step {step['id']!r}: `approved_by` names {step['approved_by']!r}, which has `when` "
            "and so isn't certain to run.",
            (*path, "approved_by"),
        )
    arrivals: set[str] = set()
    if gate is not None and gate["type"] == "gate" and gate["id"] in certain:
        _follow(steps, {"before"}, source, creating["id"], arrivals, step["approved_by"])
    if gate is None or gate["type"] != "gate" or gate["id"] not in certain or "open" in arrivals:
        return _Problem(
            f"Step {step['id']!r}: `approved_by` names {step['approved_by']!r}, which must be a "
            f"Gate on every path from Step {source!r} to Step {creating['id']!r}, so that the "
            "Answer approves the list it saw.",
            (*path, "approved_by"),
        )
    if _delegates(file_id, step["workflow"]):
        return _Problem(
            f"Step {step['id']!r}: `workflow` names {step['workflow']!r}, which has a Delegate "
            "step. A Child Run may not delegate.",
            (*path, "workflow"),
        )
    if _declares_assessment(step["workflow"]):
        return _Problem(
            f"Step {step['id']!r}: `workflow` names {step['workflow']!r}, which declares `assess`. "
            "A Child Run may not change its Task's Assessment.",
            (*path, "workflow"),
        )
    return None


def _join_problem(steps: list[dict], step: dict, path: _Path) -> _Problem | None:
    """What is wrong with a Join step: it must name a Delegate step certain to have run before it,
    so that there are Child Runs to wait for.
    """
    certain = _certain_before(steps, step["id"], set()) or set()
    named = next((s for s in walk(steps) if s["id"] == step["delegate"]), None)
    if named is None or named["type"] != "delegate" or named["id"] not in certain:
        return _Problem(
            f"Step {step['id']!r}: `delegate` names {step['delegate']!r}, which must be a "
            "Delegate step that comes before it.",
            (*path, "delegate"),
        )
    return None


def _combine_problem(steps: list[dict], step: dict, path: _Path) -> _Problem | None:
    """What is wrong with a Combine step: it must name a Join step certain to have run before it,
    so that no Child Run is still committing when it merges.
    """
    certain = _certain_before(steps, step["id"], set()) or set()
    named = next((s for s in walk(steps) if s["id"] == step["join"]), None)
    if named is None or named["type"] != "join" or named["id"] not in certain:
        return _Problem(
            f"Step {step['id']!r}: `join` names {step['join']!r}, which must be a Join step "
            "that comes before it on every path.",
            (*path, "join"),
        )
    return None


def _merge_problem(steps: list[dict], step: dict, path: _Path) -> _Problem | None:
    """What is wrong with where a Merge step is: nothing but a Condition or a Notify step may
    follow it on any path, which also makes it the only Merge step on its path; and an Agent step
    that changes files or a Combine step must be certain to have run before it, so that there is
    something to merge on every path.
    """
    after = _after(steps, step["id"]) or []
    for later in after:
        if later["type"] not in ("condition", "notify"):
            what = (
                "A path may have only one Merge step"
                if later["type"] == "merge"
                else "Only a Condition or a Notify step may come after a Merge step"
            )
            return _Problem(
                f"Step {later['id']!r} comes after the Merge step {step['id']!r} on a path: "
                f"{what}.",
                (*_path_of(steps, later["id"]), "type"),
            )
    if not _something_before(steps, step["id"], False):
        return _Problem(
            f"Step {step['id']!r}: a Merge step needs an Agent step that changes files, or a "
            "Combine step, before it on every path, so that there is something to merge. A Step "
            "with `when` isn't certain to run.",
            (*path, "type"),
        )
    return None


def _changes_or_combines(step: dict) -> bool:
    """Whether this Step is certain to give a branch something to merge: an Agent step that
    changes files, a Combine step, or a Condition whose every branch has one (`otherwise`
    included: a Condition always takes one branch). A Step with `when` is not certain to run.
    """
    if "when" in step:
        return False
    if step["type"] == "condition":
        return all(_gives_something(branch) for _, branch in _branches(step, ()))
    return step["type"] == "combine" or (
        step["type"] == "agent" and step.get("changes_files", True)
    )


def _gives_something(steps: list[dict]) -> bool:
    return any(_changes_or_combines(step) for step in steps)


def _something_before(steps: list[dict], target: str, given: bool) -> bool | None:
    """Whether something to merge is certain before the `target` Step, `given` saying that it
    was before `steps`; None if the target is not among them.
    """
    for step in steps:
        if step["id"] == target:
            return given
        if step["type"] == "condition":
            for _, branch in _branches(step, ()):
                if (found := _something_before(branch, target, given)) is not None:
                    return found
        given = given or _changes_or_combines(step)
    return None


def _after(steps: list[dict], target: str) -> list[dict] | None:
    """Every Step that may come after the `target` Step on some path, the Steps of the branches
    of a Condition among them, or None if the target is not among `steps`.
    """
    for index, step in enumerate(steps):
        if step["id"] == target:
            return list(walk(steps[index + 1 :]))
        if step["type"] == "condition":
            for _, branch in _branches(step, ()):
                if (found := _after(branch, target)) is not None:
                    return [*found, *walk(steps[index + 1 :])]
    return None


def _path_of(steps: list[dict], step_id: str) -> _Path:
    """Where the Step with this id is in the tree."""
    return next(path for path, step in _placed(steps, ("steps",)) if step["id"] == step_id)


def _certain_before(steps: list[dict], target: str, known: set[str]) -> set[str] | None:
    """The ids of the Steps certain to have run before the `target` Step, or None if it is not
    among `steps`. Nothing in the branches of a Condition is certain after it, nor is a Step
    with `when`.
    """
    known = set(known)
    for step in steps:
        if step["id"] == target:
            return known
        if step["type"] == "condition":
            for _, branch in _branches(step, ()):
                if (found := _certain_before(branch, target, known | {step["id"]})) is not None:
                    return found
        if "when" not in step:
            known.add(step["id"])
    return None


def _on_disk_is(workflow_id: str, test: Callable[[Any], bool]) -> bool:
    """Whether the valid Workflow file with this id, as it is on disk, satisfies `test`."""
    if not _ID.fullmatch(workflow_id):
        return False
    for extension in EXTENSIONS:
        path = workflows_directory() / f"{workflow_id}{extension}"
        if path.is_file():
            try:
                document, problem = load(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                return False
            return problem is None and test(document)
    return False


def _delegates(file_id: str, workflow_id: str) -> bool:
    """Whether the Workflow file with this id, as it is on disk, has a Delegate step. The file
    being checked is the one with `file_id`, and it has one, which is what is being checked.
    """
    return workflow_id == file_id or _on_disk_is(workflow_id, has_delegate_step)


def _declares_assessment(workflow_id: str) -> bool:
    """Whether the Workflow file with this id, as it is on disk, declares `assess` on any Step."""
    return _on_disk_is(workflow_id, declares_assessment)


def peek_name(workflow_id: str) -> str:
    """The name the Workflow file with this id gives itself, as it is on disk, without checking
    the file; its id where it has none that can be read.
    """
    if _ID.fullmatch(workflow_id):
        for extension in EXTENSIONS:
            path = workflows_directory() / f"{workflow_id}{extension}"
            if path.is_file():
                try:
                    document, problem = load(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError):
                    break
                if problem is None and (name := name_in(document)):
                    return name
                break
    return workflow_id


def has_delegate_step(document: Any) -> bool:
    """Whether a Workflow document, which may not be valid, has a Delegate step anywhere."""
    return _any_step(document.get("steps") if isinstance(document, dict) else None)


def declares_assessment(document: Any) -> bool:
    """Whether a Workflow document, which may not be valid, declares `assess` on any Step."""
    return _any_step(document.get("steps") if isinstance(document, dict) else None, "assess")


def _any_step(steps: Any, declaring: str | None = None) -> bool:
    """Whether any Step of this tree is a Delegate step, or with `declaring`, has that key."""
    if not isinstance(steps, list):
        return False
    for step in steps:
        if not isinstance(step, dict):
            continue
        if (step.get("type") == "delegate") if declaring is None else (declaring in step):
            return True
        if any(_any_step(branch, declaring) for _, branch in child_lists(step)):
            return True
    return False


def _follow(
    steps: list[dict],
    states: set[str],
    source: str,
    target: str,
    arrivals: set[str],
    gate: str | None = None,
) -> set[str]:
    """Follow the Steps in the order a Run reaches them, from the `states` ahead of them, each
    `before` the `source` Step, `open` after it with no Gate since, or `gated`. The states in which
    the `target` Step is reached are added to `arrivals`. Returns the states after the Steps. Any
    Gate closes a path, or only the one with the id `gate` where that is given. A Gate with
    `when` may be skipped, so it closes none. A Condition may take any branch; a Repeat runs
    its body in Passes (`_follow_repeat`).
    """
    for step in steps:
        if step["id"] == target:
            arrivals |= states
        if step["id"] == source:
            states = {"open"}
        elif step["type"] == "gate" and gate in (None, step["id"]) and "when" not in step:
            states = {"gated" if state == "open" else state for state in states}
        elif step["type"] == "condition":
            after: set[str] = set()
            for branch in (*step["cases"].values(), step["otherwise"]):
                after |= _follow(branch, set(states), source, target, arrivals, gate)
            states = after
        elif step["type"] == "repeat":
            states = _follow_repeat(step, states, source, target, arrivals, gate)
    return states


def _follow_repeat(
    step: dict,
    states: set[str],
    source: str,
    target: str,
    arrivals: set[str],
    gate: str | None,
) -> set[str]:
    """`_follow` for a Repeat step, which a Run leaves as `repeating.settle` says: in any Pass at
    the check of `until`, which skips the rest of the Pass; and at the end of the last Pass only
    where a Guard lets an unmet Repeat carry on and `last_pass` doesn't end it at the check.
    Returns the states of all the places where it can be left.
    """
    from cdeck.workflows import repeating  # here: it imports this module

    body = step["steps"]
    last = repeating.last_named(step)
    check = next(index for index, inner in enumerate(body) if inner["id"] == last) + 1
    left: set[str] = set()
    for _ in range(step["max"]):
        states = _follow(body[:check], states, source, target, arrivals, gate)
        left |= states
        states = _follow(body[check:], states, source, target, arrivals, gate)
    met = step.get("guard", {}).get("when", {}).get("met", [])
    carries_on_unmet = "false" in map(_enum_text, met)
    if carries_on_unmet and step.get("last_pass") != "check_only":
        left |= states
    return left


def _output_fields(step: dict) -> dict[str, Any]:
    """The fields of an Agent step's output, each as its schema with whether it is `_required`."""
    output = step.get("output", {})
    return {
        name: (schema if isinstance(schema, dict) else {})
        | {"_required": name in output.get("required", [])}
        for name, schema in output.get("properties", {}).items()
    }


def _ask_problem(step: dict, path: _Path) -> _Problem | None:
    """What is wrong with how an Agent step's `ask` names its output."""
    fields = _output_fields(step)
    for name, values in step["ask"]["when"].items():
        at = (*path, "ask", "when", name)
        schema_of_field = fields.get(name, {})
        if not schema_of_field.get("_required") or not isinstance(
            schema_of_field.get("enum"), list
        ):
            return _Problem(
                f"Step {step['id']!r}: `ask.when` names {name!r}, which must be a required `enum` "
                "of the step's `output`.",
                at,
            )
        strays = [v for v in values if v not in map(_enum_text, schema_of_field["enum"])]
        if strays:
            return _Problem(
                f"Step {step['id']!r}: `ask.when` gives {name!r} the value {strays[0]!r}, which "
                "is not a value of its `enum`.",
                at,
            )
    questions = step["ask"]["questions"]
    schema_of_field = fields.get(questions, {})
    if not schema_of_field.get("_required") or schema_of_field.get("type") != "string":
        return _Problem(
            f"Step {step['id']!r}: `ask.questions` names {questions!r}, which must be a required "
            "text field (`type: string`) of the step's `output`.",
            (*path, "ask", "questions"),
        )
    return None


def _pull_request_problem(step: dict, path: _Path) -> _Problem | None:
    """What is wrong with a step's `pull_request`: it must be read-only, and `body` must name a
    text field of its output.
    """
    if step.get("changes_files", True):
        return _Problem(
            f"Step {step['id']!r} writes the Pull request's description, so it must have "
            "`changes_files: false`.",
            (*path, "pull_request"),
        )
    body = step["pull_request"]["body"]
    if _output_fields(step).get(body, {}).get("type") != "string":
        return _Problem(
            f"Step {step['id']!r}: `pull_request.body` names {body!r}, which must be a text field "
            "(`type: string`) of the step's `output`.",
            (*path, "pull_request", "body"),
        )
    return None


def _assess_problem(
    step: dict, path: _Path, context: ValidationContext, document: dict
) -> _Problem | None:
    """What is wrong with how an Agent or Model step's `assess` names its output (ADR-0061).
    `when` names required `enum`s, `kind` a text field cdeck gives every Kind (or an `enum` of
    Kinds), `effort` a text field with an `enum` of Efforts, `areas` an array of such text,
    `reason` a required text field, and `note` a text field, on no Model step with a `backend`.
    """
    fields = _output_fields(step)
    assess = step["assess"]
    for name, values in assess["when"].items():
        at = (*path, "assess", "when", name)
        schema_of_field = fields.get(name, {})
        if not schema_of_field.get("_required") or not isinstance(
            schema_of_field.get("enum"), list
        ):
            return _Problem(
                f"Step {step['id']!r}: `assess.when` names {name!r}, which must be a required "
                "`enum` of the step's `output`.",
                at,
            )
        strays = [v for v in values if v not in map(_enum_text, schema_of_field["enum"])]
        if strays:
            return _Problem(
                f"Step {step['id']!r}: `assess.when` gives {name!r} the value {strays[0]!r}, which "
                "is not a value of its `enum`.",
                at,
            )
    if "kind" in assess and (
        problem := _assess_text_problem(
            step,
            path,
            "kind",
            fields,
            _of_named_projects(document, context.kind_names),
            "Kind of the Projects the file names",
        )
    ):
        return problem
    if "effort" in assess:
        name, at = assess["effort"], (*path, "assess", "effort")
        field = fields.get(name, {})
        if field.get("type") != "string" or not isinstance(field.get("enum"), list):
            return _Problem(
                f"Step {step['id']!r}: `assess.effort` names {name!r}, which must be a text "
                f"field (`type: string`) of the step's `output` with an `enum` of "
                f"{', '.join(EFFORTS)}.",
                at,
            )
        if strays := [v for v in map(_enum_text, field["enum"]) if v not in EFFORTS]:
            return _Problem(
                f"Step {step['id']!r}: `assess.effort` names {name!r}, whose `enum` has "
                f"{strays[0]!r}, which is not an Effort ({', '.join(EFFORTS)}).",
                at,
            )
    if "areas" in assess:
        name, at = assess["areas"], (*path, "assess", "areas")
        field = fields.get(name, {})
        items = field.get("items")
        if (
            field.get("type") != "array"
            or not isinstance(items, dict)
            or items.get("type") != "string"
        ):
            return _Problem(
                f"Step {step['id']!r}: `assess.areas` names {name!r}, which must be a list of "
                "text (`type: array` with `items: {type: string}`) of the step's `output`.",
                at,
            )
        known = _of_named_projects(document, context.area_names)
        enum = items.get("enum")
        if isinstance(enum, list) and (
            strays := [v for v in map(_enum_text, enum) if v not in known]
        ):
            return _Problem(
                f"Step {step['id']!r}: `assess.areas` names {name!r}, whose `items` have "
                f"{strays[0]!r}, which is not an Area of the Projects the file names "
                f"({', '.join(sorted(known)) or 'none'}).",
                at,
            )
    reason = assess["reason"]
    schema_of_field = fields.get(reason, {})
    if not schema_of_field.get("_required") or schema_of_field.get("type") != "string":
        return _Problem(
            f"Step {step['id']!r}: `assess.reason` names {reason!r}, which must be a required "
            "text field (`type: string`) of the step's `output`.",
            (*path, "assess", "reason"),
        )
    if "note" in assess:
        name, at = assess["note"], (*path, "assess", "note")
        if "backend" in step:
            return _Problem(
                f"Step {step['id']!r}: `assess.note` is not for a Model step with a `backend`, "
                "whose Assessment waits for your Dispatch.",
                at,
            )
        if fields.get(name, {}).get("type") != "string":
            return _Problem(
                f"Step {step['id']!r}: `assess.note` names {name!r}, which must be a text field "
                "(`type: string`) of the step's `output`.",
                at,
            )
    if "suggest" in assess and (problem := _suggest_problem(step, path, fields)):
        return problem
    if "overlaps" in assess:
        overlaps = assess["overlaps"]
        schema_of_field = fields.get(overlaps, {})
        items = schema_of_field.get("items")
        if (
            not schema_of_field.get("_required")
            or schema_of_field.get("type") != "array"
            or not isinstance(items, dict)
            or items.get("type") != "integer"
        ):
            return _Problem(
                f"Step {step['id']!r}: `assess.overlaps` names {overlaps!r}, which must be a "
                "required list of whole numbers (`type: array` with `items: {type: integer}`) "
                "of the step's `output`.",
                (*path, "assess", "overlaps"),
            )
    return None


def _suggest_problem(step: dict, path: _Path, fields: dict[str, Any]) -> _Problem | None:
    """What is wrong with `assess.suggest` (ADR-0089): `value` names a required `enum`, `reason`
    a text field and `related` an array of Task numbers, on no Model step with a `backend`.
    """
    named, at = step["assess"]["suggest"], (*path, "assess", "suggest")
    if "backend" in step:
        return _Problem(
            f"Step {step['id']!r}: `assess.suggest` is not for a Model step with a `backend`, "
            "whose Assessment waits for your Dispatch.",
            at,
        )
    value = fields.get(named["value"], {})
    if not value.get("_required") or not isinstance(value.get("enum"), list):
        return _Problem(
            f"Step {step['id']!r}: `assess.suggest.value` names {named['value']!r}, which must be "
            "a required `enum` of the step's `output`.",
            (*at, "value"),
        )
    if fields.get(named["reason"], {}).get("type") != "string":
        return _Problem(
            f"Step {step['id']!r}: `assess.suggest.reason` names {named['reason']!r}, which must "
            "be a text field (`type: string`) of the step's `output`.",
            (*at, "reason"),
        )
    related = fields.get(named["related"], {})
    items = related.get("items")
    if (
        related.get("type") != "array"
        or not isinstance(items, dict)
        or items.get("type") != "integer"
    ):
        return _Problem(
            f"Step {step['id']!r}: `assess.suggest.related` names {named['related']!r}, which must "
            "be a list of Task numbers (`type: array` with `items: {type: integer}`) of the "
            "step's `output`.",
            (*at, "related"),
        )
    return None


def _assess_text_problem(
    step: dict,
    path: _Path,
    key: str,
    fields: dict[str, Any],
    known: tuple[str, ...],
    what: str,
) -> _Problem | None:
    name, at = step["assess"][key], (*path, "assess", key)
    field = fields.get(name, {})
    enum = field.get("enum")
    if not (isinstance(enum, list) or field.get("type") == "string"):
        return _Problem(
            f"Step {step['id']!r}: `assess.{key}` names {name!r}, which must be a text field "
            "(`type: string`) or an `enum` of the step's `output`.",
            at,
        )
    if isinstance(enum, list) and (strays := [v for v in map(_enum_text, enum) if v not in known]):
        return _Problem(
            f"Step {step['id']!r}: `assess.{key}` names {name!r}, whose `enum` has {strays[0]!r}, "
            f"which is not a {what} ({', '.join(known)}).",
            at,
        )
    return None


def _of_named_projects(
    document: dict, by_project: Mapping[str, tuple[str, ...]]
) -> tuple[str, ...]:
    """The Kinds, or the Areas, of the Projects the file names, together, each once."""
    return tuple(
        dict.fromkeys(
            name for project in document.get("projects", []) for name in by_project.get(project, ())
        )
    )


def _texts(step: dict) -> Iterator[tuple[str, str]]:
    """Each text of the Step a reference may stand in, with the field it is."""
    for name in TEXT_FIELDS:
        if isinstance(step.get(name), str):
            yield name, step[name]


def _check_reference(
    reference: str,
    step_id: str,
    known: dict[str, dict[str, Any]],
    field: str | None = None,
    step_type: str | None = None,
) -> str | None:
    """What is wrong with the reference in the `field` of the Step (None, with no `step_type`, for
    a Guard's text).
    """
    if reference in AGENT_PROMPT_REFERENCES and (field, step_type) != ("prompt", "agent"):
        return (
            f"Step {step_id!r} names {{{{ {reference} }}}}, which only the `prompt` of an Agent "
            "step may."
        )
    if reference == "your_words" and field != "prompt":
        return (
            f"Step {step_id!r} names {{{{ your_words }}}}, which only the `prompt` of an Agent "
            "or Model step may."
        )
    if reference in (*TASK_REFERENCES, "task.title", *CONTEXT_REFERENCES):
        return None
    parts = _STEP_REFERENCE.match(reference)
    if parts and parts.group(1) in known and parts.group(2) in known[parts.group(1)]:
        return None
    return (
        f"Step {step_id!r} names {{{{ {reference} }}}}, which is not `task`, `issue`, "
        f"`task.title`, {', '.join(f'`{name}`' for name in CONTEXT_REFERENCES)} or a field of a "
        "Step certain to have run before it."
    )


def _check_condition(step: dict, path: _Path, known: dict[str, dict[str, Any]]) -> _Problem | None:
    value_path = (*path, "value")
    step_id, field_name = step["value"].split(".", 1)
    fields = known.get(step_id)
    if fields is None or field_name not in fields:
        return _Problem(
            f"Condition {step['id']!r} reads {step['value']!r}, which no Step certain to have run "
            "before it gives.",
            value_path,
        )
    schema_of_field = fields[field_name]
    if not schema_of_field.get("_required", True) or not isinstance(
        schema_of_field.get("enum"), list
    ):
        return _Problem(
            f"Condition {step['id']!r} reads {step['value']!r}, which must be a required `enum`.",
            value_path,
        )
    values = [_enum_text(v) for v in schema_of_field["enum"]]
    strays = [key for key in step["cases"] if _enum_text(key) not in values]
    if strays:
        return _Problem(
            f"Condition {step['id']!r} has the case {str(strays[0])!r}, which is not a value of "
            f"the `enum` of {step['value']!r}.",
            (*path, "cases", strays[0]),
        )
    return None


def _enum_text(value: Any) -> str:
    """A value as a Condition matches it, which is by its text."""
    return ("true" if value else "false") if isinstance(value, bool) else str(value)


def _unlisted_word(schema: Any, words: list[Any]) -> tuple[int | None, str] | None:
    """What keeps `words` from being values of the field of `schema`, which must have an `enum`:
    `(None, "")` where it has none, else the first word that is not in it, with its place; None
    where each of them is a value.
    """
    if not isinstance(schema, dict) or not isinstance(schema.get("enum"), list):
        return None, ""
    values = {_enum_text(v) for v in schema["enum"]}
    for index, word in enumerate(words):
        if (text := _enum_text(word)) not in values:
            return index, text
    return None


def _has_issue_step(steps: list[dict]) -> bool:
    return any(step["type"] == "issue" for step in walk(steps))


def _backends(steps: list[dict]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(s["backend"] for s in walk(steps) if "backend" in s))


def _changes_files(steps: list[dict]) -> bool:
    return any(s["type"] == "agent" and s.get("changes_files", True) for s in walk(steps))
