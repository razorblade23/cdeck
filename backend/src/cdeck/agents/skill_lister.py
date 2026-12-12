"""The Agent interface for listing its skills."""

from dataclasses import dataclass
from threading import Event
from typing import Protocol


@dataclass(frozen=True)
class Skill:
    """A skill as the Agent lists it, custom slash commands included."""

    name: str  # what follows the `/` that invokes it, such as `plugin:skill`
    description: str


def skill_is_known(skill: str, names: list[str]) -> bool:
    """Whether the skill is one of the names: in full, or, if it names no plugin, as the part of
    a `plugin:skill` name after its plugin.
    """
    return any(
        name == skill or (":" not in skill and name.split(":")[-1] == skill) for name in names
    )


class SkillLister(Protocol):
    def list_skills(self, working_dir: str | None, stop: Event | None = None) -> list[Skill]:
        """The skills the Agent lists in `working_dir`, custom slash commands included and those
        it marks as built-in left out, each name once. With no directory, those it lists
        regardless of Project. Listing sends no prompt, saves no conversation, runs no hooks and
        starts no MCP servers. This takes a moment. Setting `stop` cuts it short, ending whatever
        it runs.

        Raises SessionHostError if they can't be listed, as when cut short.
        """
        ...
