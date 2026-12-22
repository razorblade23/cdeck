"""How the grants a Step names add up (ADR-0013): only its own, and together."""

from cdeck.workflows.runs import merged_grants

DOCUMENT = {
    "grants": {
        "a": {"domains": ["pypi.org", "github.com"], "read": ["/opt/a"], "command_minutes": 10},
        "b": {"domains": ["github.com", "npmjs.org"], "web_tools": True, "command_minutes": 30},
        "c": {"unix_sockets": True, "read": ["/opt/c"]},
    }
}


def test_a_step_with_no_grants_gets_nothing() -> None:
    assert merged_grants(DOCUMENT, []) == {
        "domains": [],
        "read": [],
        "web_tools": False,
        "unix_sockets": False,
        "command_minutes": None,
        "caches": {},
    }


def test_several_grants_add_up() -> None:
    merged = merged_grants(DOCUMENT, ["a", "b", "c"])

    assert merged["domains"] == ["pypi.org", "github.com", "npmjs.org"]
    assert merged["read"] == ["/opt/a", "/opt/c"]
    assert merged["web_tools"] is True
    assert merged["unix_sockets"] is True
    assert merged["command_minutes"] == 30


def test_the_caches_of_several_grants_add_up() -> None:
    document = {
        "grants": {
            "crates": {"caches": {"CARGO_HOME": "cargo"}},
            "modules": {"caches": {"GOMODCACHE": "go/mod", "CARGO_HOME": "cargo"}},
            "web": {"web_tools": True},
        }
    }

    assert merged_grants(document, ["crates", "modules", "web"])["caches"] == {
        "CARGO_HOME": "cargo",
        "GOMODCACHE": "go/mod",
    }
    assert merged_grants(document, ["web"])["caches"] == {}


def test_a_grant_widens_only_the_step_that_names_it() -> None:
    assert merged_grants(DOCUMENT, ["c"])["web_tools"] is False
    assert merged_grants(DOCUMENT, ["a"])["unix_sockets"] is False
    assert merged_grants(DOCUMENT, ["a"])["domains"] == ["pypi.org", "github.com"]
    assert merged_grants(DOCUMENT, ["b"])["read"] == []
