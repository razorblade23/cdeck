"""The Agent interface for an Agent step (ADR-0019), beside launching, condensing and listing
skills (ADR-0009).

A step runs apart from cdeck under `cdeck.agents.supervisor`, which loads the adapter's builder,
parser and judge, three functions in one file that import only the standard library. cdeck needs
of the adapter only what it must know before launch, where that file is, and which of the Agent's
own paths a Grant may not read.

An adapter's file may also have `needs(request, attempt_directory, temporary)`, which declares what
its Agent's own process needs (its program, login and state, API domains), none of which a Grant
can name. The supervisor then runs the whole command in cdeck's Sandbox (ADR-0057) with the step's
reach plus those needs; an adapter without it, or one that gives None, runs as it builds. See
`cdeck.agents.supervisor` for its keys. Its builder turns no Grant into a boundary.

The request the builder is given is the JSON of `request.json`, which cdeck writes. It holds
intent, never an Agent's flags:

- `format`: 1
- `conversation_id`: the id `new_conversation_id` made
- `prompt`: what the step is told, opening with the skill's invocation
- `skill`: the skill's name, or None
- `directory`: where the step runs
- `changes_files`: whether it may write in that directory
- `grants`: what widens it: `domains`, `read` (paths), `web_tools`, `unix_sockets`,
  `command_minutes` and `caches`, a mapping of variable name to a relative path inside the step's
  private cache (`XDG_CACHE_HOME`), where the builder sets each variable to that directory, which
  the supervisor has made. Absent means empty
- `task_files`: the directory of the files you uploaded for the Run's Task, which the step may read
  and never write, or None. It is cdeck's own doing and no Grant (ADR-0041)
- `tasks_folder`: a folder in the step's temporary directory with the Project's other Tasks, which
  the step may read and never write, absent unless its prompt names it (ADR-0089). The supervisor
  makes it and sets the key
- `output_schema`: a JSON Schema with a top-level object, or None
- `limits`: `minutes`, `usd` and `turns`, any but the first two possibly None
- `model`: or None
- `thinking`: the Thinking level of an Agent step, `low`, `medium`, `high`, `xhigh` or `max`, or
  None, which leaves it to the Agent (ADR-0033)
- `no_tools`: true for a Model step, which is given no tool at all (ADR-0028); absent means false
"""

from collections.abc import Mapping, Sequence
from typing import Protocol


class StepAdapter(Protocol):
    display_name: str  # what messages call the Agent
    # Whether `new_conversation_id` is the Agent's own conversation id. An Agent that makes its
    # own (Codex) gives it in its output, as the fact `conversation_id` of the outcome, and a
    # `conversation` event with its `id`, once it has begun; the id made is then only the
    # Attempt's, and a step that dies before the Agent gives one has no conversation to Resume.
    gives_conversation_id: bool
    # Whether the step's skill is checked against the Agent's skill list before launch, for an
    # Agent that takes an unknown skill's name for text and spends on it, and does not say so
    # (Codex). One that says so in its own output (Claude Code) is left to.
    checks_skill_before_launch: bool
    # Whether the Agent offers models of its own to choose from, as the choice made at Dispatch
    # and the Default model are among (Claude Code). A step of one that does not runs only with
    # the `model:` it names, passed to the Agent as that Agent calls it.
    offers_models: bool

    @property
    def module_path(self) -> str:
        """The file holding the builder, parser and judge, which the supervisor loads by path."""
        ...

    @property
    def credential_paths(self) -> Mapping[str, Sequence[str]]:
        """The Agent's own files and directories that hold credentials, written from `~` or `/`,
        each with the paths inside it, relative to it, that a Grant may read all the same.
        """
        ...

    def new_conversation_id(self) -> str:
        """An id for a new conversation, which no other has, known before launch so that it is
        known should the step die; for an Agent that makes its own, one for the Attempt alone.
        It holds no space or line break.
        """
        ...

    def skill_invocation(self, skill: str) -> str:
        """What a prompt opens with to invoke the skill, which is given the rest of the prompt."""
        ...
