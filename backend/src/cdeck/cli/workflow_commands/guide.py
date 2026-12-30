"""`cdeck workflow guide`: how to update copies of the shipped Workflows (ADR-0079), as one
Markdown document: the guide, the block that makes Codex the reviewer, and the skills `breakdown`
names. The last two are printed from their one place in the package.
"""

import argparse
from importlib import resources

from cdeck.cli.context import Context

NAME = "guide"
HELP = "Print how to update your Workflow copies. Needs no running cdeck and no Project."
TAKES_OPTIONS = False
SKILLS = ("breakdown-grill", "breakdown-spec", "breakdown-tickets")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    pass


def run(ctx: Context, args: argparse.Namespace) -> None:
    workflows = resources.files("cdeck") / "workflows"
    parts = [_read(resources.files("cdeck.cli") / "workflow_guide.md")]
    parts.append(_read(workflows / "codex-review.md"))
    licence = _read(workflows / "skills" / "LICENSE")
    parts.append(f"# The shipped skills of `breakdown`\n\nTheir licence:\n\n{licence}")
    for name in SKILLS:
        text = _read(workflows / "skills" / name / "SKILL.md")
        parts.append(f"## `{name}/SKILL.md`\n\n````markdown\n{text}````\n")
    ctx.stdout.write("\n".join(parts))


def _read(path) -> str:  # noqa: ANN001 (a `Traversable` of importlib)
    return path.read_text(encoding="utf-8")
