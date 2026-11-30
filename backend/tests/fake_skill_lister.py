from collections.abc import Callable
from threading import Event

from cdeck.agents.skill_lister import Skill
from cdeck.session_errors import SessionHostError


class FakeSkillLister:
    """A skill lister that lists what a test sets."""

    def __init__(self) -> None:
        # The skills listed regardless of Project, and those listed besides them in each working
        # directory, which a test sets.
        self.global_skills: list[Skill] = []
        self.project_skills: dict[str, list[Skill]] = {}
        # Why listing the skills fails, by the working directory; None for the global listing.
        self.skill_listing_failures: dict[str | None, str] = {}
        # The working directory of each listing asked for; None for a global one.
        self.skill_listings: list[str | None] = []
        # What the latest listing of skills was given to be cut short with.
        self.skill_listing_stop: Event | None = None
        # Called once, during the next listing of skills.
        self.during_skill_listing: Callable[[], object] | None = None

    def list_skills(self, working_dir: str | None, stop: Event | None = None) -> list[Skill]:
        self.skill_listing_stop = stop
        self.skill_listings.append(working_dir)
        hook, self.during_skill_listing = self.during_skill_listing, None
        if hook is not None:
            hook()
        if working_dir in self.skill_listing_failures:
            raise SessionHostError(self.skill_listing_failures[working_dir])
        if working_dir is None:
            return list(self.global_skills)
        # As Claude Code does, a directory's listing holds the global skills too.
        listed = {s.name: s for s in self.global_skills}
        listed.update({s.name: s for s in self.project_skills.get(working_dir, [])})
        return list(listed.values())
