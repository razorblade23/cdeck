"""How a step's scope is entered and closed when systemd answers late or not at all (ADR-0083).
Systemd is stood in for, so that nothing here moves the test's own process or needs a user manager.
"""

import json
from pathlib import Path

import pytest

from cdeck.agents import step_scope
from cdeck.workflows import records

NAME = "cdeck-step-stand-in.scope"
TAKEN = step_scope.Reply("")
REFUSED = step_scope.Reply(refused=True)
LATE = step_scope.Reply(timed_out=True)
UNRUNNABLE = step_scope.Reply()


class Systemd:
    """Answers each call from `replies`, the last one for all that follow, and moves the process
    into the scope from the `moves_at`th look at its cgroup on, if any.
    """

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, *replies: step_scope.Reply, moves_at: int | None
    ) -> None:
        self.replies, self.moves_at = list(replies), moves_at
        self.calls: list[list[str]] = []
        self.looks = 0
        monkeypatch.setattr(step_scope, "_call", self._call)
        monkeypatch.setattr(step_scope, "_own_cgroup", self._own_cgroup)
        monkeypatch.setattr(step_scope, "MOVE_SECONDS", 0.05)

    def _call(self, command: list[str]) -> step_scope.Reply:
        self.calls.append(command)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]

    def _own_cgroup(self) -> Path:
        self.looks += 1
        moved = self.moves_at is not None and self.looks >= self.moves_at
        return Path("/nowhere") / (NAME if moved else "cdeck.scope")

    def asked(self) -> list[str]:
        """Each call as its verb, with whether a start named OOMPolicy."""
        return [
            ("start with policy" if "OOMPolicy" in call else "start")
            if "StartTransientUnit" in call
            else call[2]
            for call in self.calls
        ]


def test_a_refused_start_is_tried_again_without_the_property_an_older_systemd_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    systemd = Systemd(monkeypatch, REFUSED, TAKEN, moves_at=1)

    scope, left = step_scope.enter(NAME, None)

    assert systemd.asked() == ["start with policy", "start"]
    assert scope is not None and scope.name == NAME and not left


@pytest.mark.parametrize("reply", [LATE, TAKEN], ids=["reply lost", "taken"])
def test_the_scope_is_used_if_the_process_is_moved_however_the_call_ended(
    monkeypatch: pytest.MonkeyPatch, reply: step_scope.Reply
) -> None:
    systemd = Systemd(monkeypatch, reply, moves_at=3)

    scope, left = step_scope.enter(NAME, None)

    assert systemd.asked() == ["start with policy"]  # no second one: the unit may exist
    assert scope is not None and scope.name == NAME and not left


@pytest.mark.parametrize("reply", [LATE, TAKEN], ids=["reply lost", "taken"])
@pytest.mark.parametrize(
    ("stop", "left"), [(TAKEN, False), (REFUSED, True), (LATE, True)], ids=["yes", "no", "late"]
)
def test_a_move_that_has_not_come_is_stopped_or_the_scope_is_left_to_be_closed(
    monkeypatch: pytest.MonkeyPatch, reply: step_scope.Reply, stop: step_scope.Reply, left: bool
) -> None:
    systemd = Systemd(monkeypatch, reply, stop, moves_at=None)

    assert step_scope.enter(NAME, None) == (None, left)

    assert systemd.asked() == ["start with policy", "stop"]
    assert systemd.calls[-1][-1] == NAME


@pytest.mark.parametrize(
    "replies", [(UNRUNNABLE,), (REFUSED, REFUSED)], ids=["no busctl", "no bus"]
)
def test_where_no_scope_can_be_made_nothing_is_waited_for(
    monkeypatch: pytest.MonkeyPatch, replies: tuple[step_scope.Reply, ...]
) -> None:
    systemd = Systemd(monkeypatch, *replies, moves_at=None)

    assert step_scope.enter(NAME, None) == (None, False)

    assert systemd.looks == 0
    assert len(systemd.calls) == len(replies)


@pytest.mark.heavy
def test_a_refusal_a_timeout_and_a_missing_program_are_told_apart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert step_scope._call(["true"]) == TAKEN
    assert step_scope._call(["false"]) == REFUSED
    assert step_scope._call(["/nowhere/busctl"]) == UNRUNNABLE
    monkeypatch.setattr(step_scope, "CALL_SECONDS", 0.05)
    assert step_scope._call(["sleep", "1"]) == LATE


def shown(**properties: str) -> step_scope.Reply:
    return step_scope.Reply("".join(f"{key}={value}\n" for key, value in properties.items()))


@pytest.mark.parametrize(
    ("replies", "done", "answered"),
    [
        ((LATE,), False, False),
        ((shown(LoadState="not-found"),), True, True),
        # Stopped, and systemd can't be asked how it ended: it is not reset, so as to keep that.
        ((shown(LoadState="loaded"), TAKEN, TAKEN, LATE), False, False),
        # Still there and failed after all that.
        ((shown(LoadState="loaded", ActiveState="failed"),), False, True),
    ],
    ids=["can't ask", "no such scope", "lost on the way", "still there"],
)
def test_closing_is_done_only_on_a_definite_answer_that_the_scope_is_gone(
    monkeypatch: pytest.MonkeyPatch,
    replies: tuple[step_scope.Reply, ...],
    done: bool,
    answered: bool,
) -> None:
    Systemd(monkeypatch, *replies, moves_at=None)

    closing = step_scope.close(NAME, None)

    assert (closing.done, closing.answered) == (done, answered)


# --- cdeck's records of what is still to be closed -----------------------------------------------


def a_left_scope(runs: Path, number: int) -> Path:
    """The record of an Attempt whose supervisor has gone without an outcome."""
    directory = runs / "1" / f"step-{number}-attempt-1-x"
    directory.mkdir(parents=True)
    status = {"pid": 2**30, "scope": f"cdeck-step-{number}.scope", "memory_limit": None}
    (directory / "status.json").write_text(json.dumps(status))
    return directory


@pytest.fixture
def runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(records, "runs_directory", lambda: tmp_path)
    monkeypatch.setattr(records, "_unclosed", {})
    monkeypatch.setattr(records, "_to_discard", set())
    return tmp_path


def closer(monkeypatch: pytest.MonkeyPatch, **answer: bool) -> list[str]:
    asked: list[str] = []

    def close(name: str, limit: int | None) -> step_scope.Closing:
        asked.append(name)
        return step_scope.Closing(**answer)

    monkeypatch.setattr(step_scope, "close", close)
    return asked


def test_the_startup_sweep_asks_once_of_a_systemd_that_does_not_answer(
    runs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directories = [a_left_scope(runs, number) for number in (1, 2, 3)]
    asked = closer(monkeypatch, done=False, answered=False)

    records.clean_up_after_all_supervisors()

    assert len(asked) == 1
    assert not any((directory / records.CLOSED_FILE).exists() for directory in directories)

    asked = closer(monkeypatch, done=True)
    records.retry_closings()

    assert len(asked) == 3
    assert all((directory / records.CLOSED_FILE).exists() for directory in directories)


def test_closing_is_given_up_after_a_number_of_tries(
    runs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = a_left_scope(runs, 1)
    monkeypatch.setattr(records, "CLOSE_RETRIES", 3)
    asked = closer(monkeypatch, done=False, answered=False)
    records.discard(directory)
    assert asked == []  # the caller holds the write lock

    for _ in range(10):
        records.retry_closings()

    assert len(asked) == 3
    assert directory.exists()  # kept, as its scope was never closed
