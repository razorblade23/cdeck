"""The Workflow examples in the public docs (website/) are ones cdeck accepts.

A `yaml` block is a whole Workflow file, or a list of Steps, whose fields are checked but not what
they name. Any other piece, such as a lone `guard:`, says so: ```yaml fragment
"""

import re
import textwrap
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

from cdeck.workflows import files
from cdeck.workflows.read_paths import ReadPathPolicy
from cdeck.workflows.validation_context import ValidationContext

WEBSITE = Path(__file__).parents[2] / "website"
PAGES = WEBSITE / "src/content/docs"
# The files a page shows whole: Pantry's Workflows, and the stages of the tutorial.
SHOWN = ("media/pantry/workflows", "media/tutorial")
BLOCK = re.compile(r"^([ \t]*)```ya?ml\b([^\n]*)\n(.*?)^\1```", re.MULTILINE | re.DOTALL)

CONTEXT = ValidationContext(
    project_names=frozenset({"Pantry"}),
    backend_names=frozenset({"local"}),
    read_paths=ReadPathPolicy(database_file=None, agent_paths={}),
    kind_names={"Pantry": ("technical", "human", "design", "docs")},
    area_names={"Pantry": ("recipes", "shopping-list", "sync")},
)


def problem(text: str) -> str | None:
    document = yaml.safe_load(text)
    if isinstance(document, dict) and "steps" in document and "version" in document:
        return files.check("example", text, CONTEXT).error
    if isinstance(document, list) and all(isinstance(s, dict) and "type" in s for s in document):
        whole = {"version": 2, "projects": ["Pantry"], "steps": document}
        return next(
            (e.message for e in Draft202012Validator(files.schema()).iter_errors(whole)), None
        )
    return "neither a Workflow file nor a list of Steps: mark the block ```yaml fragment"


def examples() -> list:
    found = [
        pytest.param(p.read_text(), id=f"{Path(folder).name}/{p.name}")
        for folder in SHOWN
        for p in sorted((WEBSITE / folder).glob("*.yaml"))
    ]
    for page in sorted([*PAGES.rglob("*.mdx"), *PAGES.rglob("*.md")]):
        text = page.read_text()
        for block in BLOCK.finditer(text):
            if "fragment" in block[2].split():
                continue
            line = text.count("\n", 0, block.start()) + 1
            found.append(
                pytest.param(textwrap.dedent(block[3]), id=f"{page.relative_to(PAGES)}:{line}")
            )
    return found


@pytest.mark.parametrize("text", examples())
def test_an_example_is_one_cdeck_accepts(text: str) -> None:
    assert problem(text) is None


def test_each_stage_of_the_tutorial_keeps_the_steps_of_the_one_before() -> None:
    stages = [
        [step["id"] for step in yaml.safe_load(path.read_text())["steps"]]
        for path in sorted((WEBSITE / "media/tutorial").glob("*.yaml"))
    ]
    assert len(stages) == 6
    for before, after in zip(stages, stages[1:], strict=False):
        assert [step for step in after if step in before] == before
        assert len(after) == len(before) + 1


def test_a_wrong_example_is_told() -> None:
    assert problem("- {id: a, type: gate, message: Hi}")
    assert problem("version: 2\nprojects: [Pantry]\nsteps:\n- {id: a, type: notify}")
    assert problem("guard: {}")
