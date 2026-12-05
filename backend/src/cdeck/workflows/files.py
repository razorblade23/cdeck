"""Reading Workflow files and checking them against the schema cdeck publishes (ADR-0014).

Files are read afresh each time they are asked for, and a file that is not valid is returned
with its error: nothing is kept of an earlier version that was.
"""

import json
import re
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match

from cdeck.data_dir import config_directory
from cdeck.workflows.read_paths import ReadPathPolicy

EXTENSIONS = (".yaml", ".yml")  # in order of preference: where both exist, `.yaml` is read

# What a file name without its extension must be to identify a Workflow.
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
NAME_RULE = (  # the same in words
    "before its extension, a file name may use only ASCII letters, digits, `.`, `_` and `-`, and "
    "must start with a letter or digit."
)

REFERENCE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_STEP_REFERENCE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*)\.([A-Za-z_][A-Za-z0-9_]*)$")
# The text of a Step a `{{ ... }}` may stand in; Labels are literal and `output` is a schema.
_TEXT_FIELDS = ("prompt", "message", "comment")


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
    uses_issue: bool = False
    changes_files: bool = False
    # The label of the file's Trigger, if it has one, and whether it is switched on (ADR-0018).
    trigger_label: str | None = None
    trigger_enabled: bool = True
    document: dict[str, Any] | None = field(default=None, compare=False)

    def names_project(self, project_name: str) -> bool:
        """Whether the Workflow is for this Project, or cannot say whom it is for."""
        return self.projects is None or project_name in self.projects


def workflows_directory() -> Path:
    return config_directory() / "workflows"


@cache
def schema() -> dict[str, Any]:
    """The JSON Schema every Workflow file is checked against, as cdeck publishes it."""
    return json.loads((Path(__file__).parent / "schema.json").read_text())


def read_all(project_names: Collection[str], read_paths: ReadPathPolicy) -> list[WorkflowFile]:
    """Every Workflow file, in order of file name, read now."""
    ordered = sorted(listed_paths().values(), key=lambda p: p.name)
    return [read_path(p, project_names, read_paths) for p in ordered]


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


def read(
    file_id: str, project_names: Collection[str], read_paths: ReadPathPolicy
) -> WorkflowFile | None:
    """The Workflow file with this id, read now, or None where there is none."""
    if not _ID.fullmatch(file_id):
        return None
    for extension in EXTENSIONS:
        path = workflows_directory() / f"{file_id}{extension}"
        if path.is_file():
            return read_path(path, project_names, read_paths)
    return None


def read_path(
    path: Path, project_names: Collection[str], read_paths: ReadPathPolicy
) -> WorkflowFile:
    file_id = path.stem
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return _invalid(file_id, None, name_problem_of(file_id) or _unreadable(_first_line(error)))
    return check(file_id, text, project_names, read_paths)


def compose(text: str) -> yaml.Node | None:
    """The tree of a file's text, saying where in the text each part stands."""
    return yaml.compose(text, Loader=_Loader)


def check(
    file_id: str, text: str, project_names: Collection[str], read_paths: ReadPathPolicy
) -> WorkflowFile:
    """What the file with this id would be if it held this text, whose newlines are `\\n`."""
    # Told before anything wrong with the content, as a renaming is needed whatever it holds.
    name_problem = name_problem_of(file_id)
    document, problem = load(text)
    if problem is not None:
        return _invalid(file_id, None, name_problem or problem)
    if not isinstance(document, dict):
        problem = "The file must be a mapping with `version`, `projects` and `steps`."
        return _invalid(file_id, None, name_problem or problem)

    if (
        (problem := name_problem)
        or (problem := _schema_problem(document))
        or (problem := _meaning_problem(document, project_names, read_paths))
    ):
        return _invalid(file_id, document, problem)
    return WorkflowFile(
        id=file_id,
        name=document.get("name") or file_id,
        description=document.get("description"),
        projects=tuple(document["projects"]),
        error=None,
        uses_issue=_uses_issue(document["steps"]),
        changes_files=_changes_files(document["steps"]),
        trigger_label=document.get("trigger", {}).get("label"),
        trigger_enabled=document.get("trigger", {}).get("enabled", True),
        document=document,
    )


def load(text: str) -> tuple[Any, str | None]:
    """What the text holds as cdeck reads YAML, whether or not it makes a Workflow, and why it
    can't be read where it can't.
    """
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
    return document, None


def _invalid(file_id: str, document: dict | None, error: str) -> WorkflowFile:
    name, description, projects = file_id, None, None
    if document is not None:
        if isinstance(document.get("name"), str) and document["name"]:
            name = document["name"]
        if isinstance(document.get("description"), str):
            description = document["description"]
        listed = document.get("projects")
        if isinstance(listed, list) and listed and all(isinstance(p, str) for p in listed):
            projects = tuple(listed)
    return WorkflowFile(file_id, name, description, projects, error)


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


def _schema_problem(document: dict) -> str | None:
    """What is wrong with the file by the schema, in the one error that matters most."""
    error = best_match(Draft202012Validator(schema()).iter_errors(document))
    if error is None:
        return None
    message = error.message
    if error.validator == "anyOf" and all(e.validator == "required" for e in error.context):
        names = ", ".join(repr(e.message.split("'")[1]) for e in error.context)
        message = f"One of {names} is required."
    where = _where(error.absolute_path)
    return f"{where}: {message}" if where else message


def _where(path: Iterator | Any) -> str:
    text = ""
    for part in path:
        text += f"[{part}]" if isinstance(part, int) else f".{part}" if text else str(part)
    return text


def _meaning_problem(
    document: dict, project_names: Collection[str], read_paths: ReadPathPolicy
) -> str | None:
    """What is wrong with a file that the schema allows: names that don't resolve, and paths that
    no Step may be given.
    """
    unknown = [p for p in document["projects"] if p not in project_names]
    if unknown:
        return (
            "`projects` names " + ", ".join(f"{p!r}" for p in unknown) + ", which is not a Project."
        )
    ids: set[str] = set()
    for step in walk(document["steps"]):
        if step["id"] in ids:
            return f"Step id {step['id']!r} is used more than once."
        ids.add(step["id"])
    grants = document.get("grants", {})
    for step in walk(document["steps"]):
        for name in step.get("grants", []):
            if name not in grants:
                return f"Step {step['id']!r} uses grants {name!r}, which the file doesn't define."
    # Every Grant, whether a Step uses it or not.
    if (problem := read_paths.grants_problem(grants, grants)) is not None:
        return problem
    for step in walk(document["steps"]):
        for label in (*step.get("add", []), *step.get("remove", [])):
            if REFERENCE.search(label):
                return f"Step {step['id']!r} names the label {label!r}: labels are literal."
    # The schema says nothing of these two, which what follows reads.
    for step in walk(document["steps"]):
        output = step.get("output", {})
        if not isinstance(output.get("properties", {}), dict):
            return f"Step {step['id']!r}: `output.properties` must be a mapping."
        if not isinstance(output.get("required", []), list):
            return f"Step {step['id']!r}: `output.required` must be a list."
    for step in walk(document["steps"]):
        if "ask" in step and (problem := _ask_problem(step)) is not None:
            return problem
    return _reference_problem(document["steps"], {})


def walk(steps: list[dict]) -> Iterator[dict]:
    """Every Step of the tree, a Condition before the Steps of its branches."""
    for step in steps:
        yield step
        if step["type"] == "condition":
            for branch in (*step["cases"].values(), step["otherwise"]):
                yield from walk(branch)


def _reference_problem(steps: list[dict], known: dict[str, dict[str, Any]]) -> str | None:
    """What is wrong with how Steps name values: a value may be named only once a Step certain to
    have run has made it.

    `known` maps a Step id to its fields, each to the schema of the field or None where it has
    none to give.
    """
    known = dict(known)
    for step in steps:
        for text in _texts(step):
            for match in REFERENCE.finditer(text):
                if (
                    problem := _check_reference(match.group(1).strip(), step["id"], known)
                ) is not None:
                    return problem
        if step["type"] == "condition":
            problem = _check_condition(step, known)
            if problem is None:
                for branch in (*step["cases"].values(), step["otherwise"]):
                    problem = problem or _reference_problem(branch, known)
            if problem:
                return problem
        elif step["type"] == "agent":
            known[step["id"]] = _output_fields(step)
        elif step["type"] == "gate":
            known[step["id"]] = {"answer": {"enum": step["answers"]}, "note": {}}
    return None


def _output_fields(step: dict) -> dict[str, Any]:
    """The fields of an Agent step's output, each as its schema with whether it is `_required`."""
    output = step.get("output", {})
    return {
        name: (schema if isinstance(schema, dict) else {})
        | {"_required": name in output.get("required", [])}
        for name, schema in output.get("properties", {}).items()
    }


def _ask_problem(step: dict) -> str | None:
    """What is wrong with how an Agent step's `ask` names its output."""
    fields = _output_fields(step)
    for name, values in step["ask"]["when"].items():
        schema_of_field = fields.get(name, {})
        if not schema_of_field.get("_required") or not isinstance(
            schema_of_field.get("enum"), list
        ):
            return (
                f"Step {step['id']!r}: `ask.when` names {name!r}, which must be a required `enum` "
                "of the step's `output`."
            )
        strays = [v for v in values if v not in map(_enum_text, schema_of_field["enum"])]
        if strays:
            return (
                f"Step {step['id']!r}: `ask.when` gives {name!r} the value {strays[0]!r}, which "
                "is not a value of its `enum`."
            )
    questions = step["ask"]["questions"]
    schema_of_field = fields.get(questions, {})
    if not schema_of_field.get("_required") or schema_of_field.get("type") != "string":
        return (
            f"Step {step['id']!r}: `ask.questions` names {questions!r}, which must be a required "
            "text field (`type: string`) of the step's `output`."
        )
    return None


def _texts(step: dict) -> Iterator[str]:
    for name in _TEXT_FIELDS:
        if isinstance(step.get(name), str):
            yield step[name]


def _check_reference(reference: str, step_id: str, known: dict[str, dict[str, Any]]) -> str | None:
    if reference in ("issue", "task.title"):
        return None
    parts = _STEP_REFERENCE.match(reference)
    if parts and parts.group(1) in known and parts.group(2) in known[parts.group(1)]:
        return None
    return (
        f"Step {step_id!r} names {{{{ {reference} }}}}, which is not `issue`, `task.title` or a "
        "field of a Step certain to have run before it."
    )


def _check_condition(step: dict, known: dict[str, dict[str, Any]]) -> str | None:
    step_id, field_name = step["value"].split(".", 1)
    fields = known.get(step_id)
    if fields is None or field_name not in fields:
        return (
            f"Condition {step['id']!r} reads {step['value']!r}, which no Step certain to have run "
            "before it gives."
        )
    schema_of_field = fields[field_name]
    if not schema_of_field.get("_required", True) or not isinstance(
        schema_of_field.get("enum"), list
    ):
        return f"Condition {step['id']!r} reads {step['value']!r}, which must be a required `enum`."
    values = [_enum_text(v) for v in schema_of_field["enum"]]
    strays = [str(key) for key in step["cases"] if _enum_text(key) not in values]
    if strays:
        return (
            f"Condition {step['id']!r} has the case {strays[0]!r}, which is not a value of the "
            f"`enum` of {step['value']!r}."
        )
    return None


def _enum_text(value: Any) -> str:
    """A value as a Condition matches it, which is by its text."""
    return ("true" if value else "false") if isinstance(value, bool) else str(value)


def _uses_issue(steps: list[dict]) -> bool:
    for step in walk(steps):
        if step["type"] == "issue":
            return True
        if any(m.group(1).strip() == "issue" for t in _texts(step) for m in REFERENCE.finditer(t)):
            return True
    return False


def _changes_files(steps: list[dict]) -> bool:
    return any(s["type"] == "agent" and s.get("changes_files", True) for s in walk(steps))
