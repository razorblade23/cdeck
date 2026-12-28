"""The Agent interface for launching it in a Session, and for what the board needs to know of it
to do so.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from cdeck.agents.reporting import ExchangeDestination


@dataclass(frozen=True)
class NewConversation:
    """A conversation that a launch begins, by sending `prompt`, under an id the Agent's adapter
    made, or with none (`id` is None) for an Agent that makes its own, which the Session reports
    once it is known. With no `prompt` (None) the Agent is given none, and waits for the user's
    first message, as if run in a terminal.
    """

    id: str | None  # opaque to all but the adapter
    prompt: str | None


@dataclass(frozen=True)
class ResumedConversation:
    """An earlier conversation that a launch continues, sending it nothing."""

    id: str


Conversation = NewConversation | ResumedConversation


@dataclass(frozen=True)
class ModelChoice:
    """A model the Agent offers to run with."""

    id: str  # what the adapter is given in `Launch.model`
    label: str  # what the user is shown


@dataclass(frozen=True)
class Launch:
    """What the Session host tells the adapter of a Session it is about to open."""

    conversation: Conversation
    working_dir: str  # where the Agent is to run
    tmux: str  # the path of tmux, for the programs that report from inside the Session
    destination: ExchangeDestination  # where the Session is to save its exchanges
    environment: Mapping[str, str]  # what the Agent inherits, as far as it can be told
    # Saves text that others must not read, such as settings holding secrets, in a file that
    # stays at least while the Session is live, and returns its path. For once per launch.
    # Raises SessionHostError if it can't.
    save_settings: Callable[[str], str]
    # The id of one of the adapter's `models` to run with, or None for the Agent's own choice.
    model: str | None = None


@dataclass(frozen=True)
class AgentCommand:
    """How to run the Agent in a Session."""

    argv: list[str]  # begins with the absolute path of the program
    environment: Mapping[str, str]  # variables to set for it, besides those it inherits


class Launcher(Protocol):
    display_name: str  # what messages call the Agent
    max_prompt_bytes: int  # the most a starting prompt may take, encoded in UTF-8

    @property
    def models(self) -> tuple[ModelChoice, ...]:
        """What a launch may run with, in the order to offer them. An Agent that lists its models
        itself may take a while to answer, and gives none if it can't.
        """
        ...

    def skill_invocation(self, skill: str) -> str:
        """What a starting prompt opens with to invoke the skill of this name, which is given the
        rest of the prompt.
        """
        ...

    def shows_stashed_draft(self, screen: str) -> bool:
        """Whether this screen of a Session, as plain text, shows that the Agent is holding a
        draft it was asked to stash. False for an Agent that has no stash, or none cdeck uses.
        """
        ...

    def command(self, launch: Launch) -> AgentCommand:
        """The command that runs the Agent in the Session, holding the conversation, with all it
        needs to report on the Session through `cdeck.agents.reporting`.

        Raises SessionHostError if there can be none, as when the Agent is not installed, its
        settings can't be put together or the prompt can't be passed to it.
        """
        ...


class ConversationNamingLauncher(Launcher, Protocol):
    """A Launcher whose Agent is given its conversation ids. An adapter whose Agent makes its own
    has no `new_conversation_id`; callers look for it by name, and begin a `NewConversation` with
    no id where there is none.
    """

    def new_conversation_id(self) -> str:
        """An id for a new conversation, which no other conversation has. It holds no space or
        line break.
        """
        ...
