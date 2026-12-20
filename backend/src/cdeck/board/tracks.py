"""What a Track's, a Kind's and an Area's name and description have in common (ADR-0061).

A Track is a rule in a Project's list (`board.routing`); the names of Kinds and Areas follow the
rules of a Track's name.
"""

import re

# A name: lowercase letters, digits and hyphens, starting with a letter.
NAME = re.compile(r"[a-z][a-z0-9-]*")
MAX_NAME = 24
MAX_DESCRIPTION = 300
# `triage` is a Project's pick of its own, and `untriaged` is what a Task without an Assessment
# shows.
RESERVED_NAMES = frozenset({"triage", "untriaged"})
MAX_NAMED = 3  # how many Tasks or Runs a refused removal names
