import pytest
from pydantic import ValidationError

from cdeck.config import Settings

# Each interval setting with its default and its upper bound.
INTERVALS = [
    ("sync_interval_seconds", 300, 86400),
    ("session_watch_interval_seconds", 1, 3600),
    ("run_observer_interval_seconds", 1, 3600),
]


@pytest.mark.parametrize(("name", "default", "bound"), INTERVALS)
def test_an_interval_out_of_range_is_refused(
    monkeypatch, name: str, default: float, bound: float
) -> None:
    for value in ["0", "-1", str(bound + 0.5), "1e300", "inf", "-inf", "nan"]:
        monkeypatch.setenv(f"CDECK_{name.upper()}", value)

        with pytest.raises(ValidationError, match=name):
            Settings(_env_file=None)


@pytest.mark.parametrize(("name", "default", "bound"), INTERVALS)
def test_an_interval_may_be_its_default_or_its_bound(
    monkeypatch, name: str, default: float, bound: float
) -> None:
    variable = f"CDECK_{name.upper()}"
    monkeypatch.delenv(variable, raising=False)

    assert getattr(Settings(_env_file=None), name) == default

    for value in [default, bound]:
        monkeypatch.setenv(variable, str(value))

        assert getattr(Settings(_env_file=None), name) == value
