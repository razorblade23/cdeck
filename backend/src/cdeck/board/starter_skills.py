"""The skills an Agent lists, and which of them are switched on as Starter skills.

Starter skills are kept per Agent, by its key. A Starter skill is switched on globally, for every
Project, or for one Project. A skill that the Agent lists globally is switched on globally or not
at all: once a listing shows a skill to be global, the Projects' own Starter skills of that name,
for that Agent, are removed.
"""

from collections.abc import Callable
from threading import Event

from sqlmodel import Session, col, delete, or_, select

from cdeck.agents.registry import CLAUDE_CODE
from cdeck.agents.skill_lister import Skill, SkillLister
from cdeck.board.errors import UpstreamFailure
from cdeck.board.models import StarterSkill
from cdeck.board.projects import get_project
from cdeck.db import lock_out_other_changes
from cdeck.session_errors import SessionHostError


def list_starter_skills(session: Session) -> list[StarterSkill]:
    """Every Starter skill: the global ones and those of every Project, archived or not."""
    query = select(StarterSkill).order_by(col(StarterSkill.project_id), col(StarterSkill.name))
    return list(session.exec(query))


def is_offered(session: Session, project_id: int, name: str, agent: str = CLAUDE_CODE) -> bool:
    """Whether a Start of the Agent in the Project offers the skill of this name: it is a Starter
    skill of that Agent globally or of that Project. The Agent is not asked.
    """
    query = select(StarterSkill).where(
        or_(col(StarterSkill.project_id).is_(None), col(StarterSkill.project_id) == project_id),
        StarterSkill.agent == agent,
        StarterSkill.name == name,
    )
    # A name can be both, until a listing removes the Project's own.
    return session.exec(query).first() is not None


def set_starter_skill(
    session: Session, project_id: int | None, name: str, on: bool, agent: str = CLAUDE_CODE
) -> None:
    """Switch the skill of this name on or off as a Starter skill of the Agent, of the Project or,
    with none, globally. Switching it to what it already is changes nothing.

    The Agent is not asked, so the skill need not be listed.
    """
    lock_out_other_changes(session)  # what is found must still be so when saved
    if project_id is not None:
        get_project(session, project_id)
    query = select(StarterSkill).where(
        StarterSkill.project_id == project_id,
        StarterSkill.agent == agent,
        StarterSkill.name == name,
    )
    found = session.exec(query).first()
    if on and found is None:
        session.add(StarterSkill(project_id=project_id, agent=agent, name=name))
    elif not on and found is not None:
        session.delete(found)
    session.commit()


def list_global_skills(
    session: Session,
    lister: SkillLister,
    on_removal: Callable[[], object],
    stop: Event,
    agent: str = CLAUDE_CODE,
) -> list[Skill]:
    """The skills the Agent lists regardless of Project. The Projects' Starter skills of those
    names are removed, and `on_removal` is called if there were any.

    Commits the session. Listing takes a moment, and no transaction is open meanwhile. Setting
    `stop` cuts it short, which fails it.
    """
    session.commit()
    skills = _list(lister, None, stop)
    removal = delete(StarterSkill).where(
        col(StarterSkill.project_id).is_not(None),
        StarterSkill.agent == agent,
        col(StarterSkill.name).in_([skill.name for skill in skills]),
    )
    removed = session.exec(removal).rowcount
    session.commit()
    if removed:
        on_removal()
    return skills


def list_project_skills(
    session: Session,
    lister: SkillLister,
    project_id: int,
    on_removal: Callable[[], object],
    stop: Event,
    agent: str = CLAUDE_CODE,
) -> list[Skill]:
    """The skills the Agent lists in the Project's working directory only, not globally.

    This lists the global skills too, to tell them apart, with the effects of
    `list_global_skills`. Those take place even if the Project's directory then can't be listed.
    """
    working_dir = get_project(session, project_id).working_dir
    shared = {skill.name for skill in list_global_skills(session, lister, on_removal, stop, agent)}
    return [skill for skill in _list(lister, working_dir, stop) if skill.name not in shared]


def _list(lister: SkillLister, working_dir: str | None, stop: Event) -> list[Skill]:
    try:
        return lister.list_skills(working_dir, stop)
    except SessionHostError as error:
        raise UpstreamFailure("skills_unlisted", str(error)) from error
