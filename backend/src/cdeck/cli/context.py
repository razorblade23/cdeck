"""What a command runs with, so that a test can give it its own."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, TextIO

from cdeck.cli.api import Api


@dataclass
class Context:
    api: Api
    cwd: str
    env: Mapping[str, str]
    stdin: TextIO
    stdout: TextIO
    stderr: TextIO

    def say(self, text: str) -> None:
        print(text, file=self.stdout)

    def warn(self, text: str) -> None:
        """Tell what is no part of the answer."""
        print(text, file=self.stderr)

    def say_json(self, value: Any) -> None:
        print(json.dumps(value, indent=2, ensure_ascii=False), file=self.stdout)
