"""The Model step kind (ADR-0056): a step a model carries out with no tools, so that it never
changes files and has no Task files to read. Its Attempts are the core's, as an Agent step's.
"""

from cdeck.workflows.step_kinds.attempts import AttemptKind


class ModelKind(AttemptKind):
    type = "model"
    group = "Work"


MODEL = ModelKind()
