from typing import Any


class DomainError(Exception):
    """Base for errors raised by board rules. `reason` is a stable, machine-readable code."""

    status_code = 500

    def __init__(self, reason: str, message: str | None = None, **data: Any) -> None:
        super().__init__(message or reason)
        self.reason = reason
        self.message = message or reason
        self.data = data

    def at(self, field: str, place: int) -> "DomainError":
        """Say which item of a list the refusal is about: `field` is the list (`tracks`) and
        `place` the item's index in it. Both go in the error body, beside `reason` and `message`.
        """
        self.data.update(field=field, place=place)
        return self


class RuleViolation(DomainError):
    """A board rule refused the operation (WIP limit reached, Project archived, ...)."""

    status_code = 409


class InvalidInput(DomainError):
    """The input is not acceptable (bad path, bad repo format, duplicate name, ...)."""

    status_code = 422


class NotFound(DomainError):
    """The referenced entity does not exist."""

    status_code = 404


class UpstreamFailure(DomainError):
    """An outside service the operation depends on could not be read."""

    status_code = 502


class Forbidden(DomainError):
    """An Agent asked for what only you may do (ADR-0036)."""

    status_code = 403
