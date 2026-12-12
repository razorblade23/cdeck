"""Which read paths a Grant may name, as `ReadPathPolicy.problem` tells them (ADR-0013)."""

from pathlib import Path

import pytest

from cdeck.agents.claude_code.stepping import ClaudeCodeStepAdapter
from cdeck.agents.codex.stepping import CodexStepAdapter
from cdeck.db import database_file, make_engine
from cdeck.workflows.read_paths import ReadPathPolicy


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty home of the test's own, with no XDG variable moving anything."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    return home


def policy(database: str | None = None) -> ReadPathPolicy:
    # The home is under pytest's temporary directory, which is under /tmp, so /tmp is left out.
    return ReadPathPolicy(
        database_file=database,
        agent_paths=ClaudeCodeStepAdapter().credential_paths,
        runtime_paths=("/run",),
    )


def refused(path: str) -> bool:
    return policy().problem(path) is not None


PROTECTED = [
    "~/.ssh",
    "~/.gnupg",
    "~/.password-store",
    "~/.local/share/keyrings",
    "~/.local/share/kwalletd",
    "~/.gnome2/keyrings",
    "~/.kde/share/apps/kwallet",
    "~/.kde4/share/apps/kwallet",
    "~/.aws",
    "~/.azure",
    "~/.config/gcloud",
    "~/.kube",
    "~/.docker",
    "~/.config/gh",
    "~/.netrc",
    "~/.git-credentials",
    "~/.config/git/credentials",
    "~/.npmrc",
    "~/.pypirc",
    "~/.cargo/credentials",
    "~/.cargo/credentials.toml",
    "~/.claude.json",
    "~/.claude",
    "~/.mozilla/firefox",
    "~/.config/mozilla",
    "~/snap/firefox/common/.mozilla/firefox",
    "~/.var/app/org.mozilla.firefox/.mozilla/firefox",
    "~/.var/app/org.mozilla.firefox/config/mozilla",
    "~/.config/google-chrome",
    "~/.config/google-chrome-beta",
    "~/.config/google-chrome-unstable",
    "~/.var/app/com.google.Chrome/config/google-chrome",
    "~/.var/app/com.google.ChromeDev/config/google-chrome-unstable",
    "~/.config/chromium",
    "~/snap/chromium/common/chromium",
    "~/.var/app/org.chromium.Chromium/config/chromium",
    "~/.config/cdeck",
    "~/.local/share/cdeck",
]


@pytest.mark.parametrize("path", PROTECTED)
def test_a_protected_location_and_what_is_inside_it_are_refused(home: Path, path: str) -> None:
    assert refused(path)
    assert refused(f"{path}/inside/it")
    assert refused(str(home / path.removeprefix("~/")))


@pytest.mark.parametrize(
    "path",
    ["~", "~/", "/", "~/.config", "~/.local", "~/.local/share", "~/.cargo", "~/snap", "~/.kde4"],
)
def test_a_path_containing_a_protected_location_is_refused(home: Path, path: str) -> None:
    assert refused(path)


def test_the_parents_of_the_home_are_refused(home: Path) -> None:
    assert refused(str(home.parent))


@pytest.mark.parametrize(
    "path",
    [
        "~/.local/bin",
        "~/.local/share/uv/python",
        "~/.nvm/versions/node/v24.11.0",
        "~/.sshx",  # compared by whole components, not as text
        "~/.config/gh-notes",
        "~/.cargo/bin",
        "/opt/toolchain",
        "/usr/share/",
    ],
)
def test_a_path_that_exposes_no_credentials_is_allowed(home: Path, path: str) -> None:
    assert policy().problem(path) is None


@pytest.mark.parametrize(
    "path",
    ["relative", "./here", "../up", ".ssh", "~root/.ssh", "$HOME/.ssh", "${HOME}", " /opt", ""],
)
def test_only_absolute_paths_and_the_home_are_accepted(home: Path, path: str) -> None:
    assert "absolute" in (policy().problem(path) or "")


@pytest.mark.parametrize(
    "path",
    ["/opt/*", "/opt/tool?", "/opt/[ab]", "/opt/a]", "/opt/{a,b}", "/opt/a}", "~/.ss*"],
)
def test_glob_characters_are_refused(home: Path, path: str) -> None:
    assert "glob" in (policy().problem(path) or "")


@pytest.mark.parametrize("path", ["/opt/a\0b", "~/a\0", "/opt/\ud800"])
def test_a_path_that_cannot_be_resolved_is_refused(home: Path, path: str) -> None:
    assert refused(path)


@pytest.mark.parametrize("path", ["//{home}/.ssh", "///{home}/.ssh", "//", "//run/user"])
def test_leading_slashes_do_not_slip_past(home: Path, path: str) -> None:
    assert refused(path.replace("/{home}", str(home)))


def test_dot_dot_is_normalized_in_the_path_as_written(home: Path) -> None:
    assert refused("~/.local/bin/../../.ssh")
    assert refused("~/.claude/skills/..")


def test_dot_dot_after_a_link_is_followed(home: Path) -> None:
    (home / ".ssh" / "sub").mkdir(parents=True)
    (home / "work").mkdir()
    (home / "work" / "link").symlink_to(home / ".ssh" / "sub")

    assert refused("~/work/link/..")  # as written, this is only ~/work


def test_dot_dot_after_a_link_is_also_collapsed_before_links_are_followed(home: Path) -> None:
    (home / ".ssh").mkdir()
    (home / "other" / "sub").mkdir(parents=True)
    (home / "work").mkdir()
    (home / "work" / "link").symlink_to(home / "other" / "sub")
    (home / "work" / "keys").symlink_to(home / ".ssh")

    # As written this is ~/work/keys, and following `link` first it is ~/other/keys.
    assert refused("~/work/link/../keys")


def test_a_link_into_a_protected_location_is_refused(home: Path) -> None:
    (home / ".ssh").mkdir()
    (home / "keys").symlink_to(home / ".ssh")

    assert refused("~/keys")
    assert refused("~/keys/id_ed25519")


def test_a_protected_location_that_is_a_link_protects_what_it_leads_to(
    home: Path, tmp_path: Path
) -> None:
    vault = tmp_path / "vault"
    (vault / "ssh").mkdir(parents=True)
    (home / ".ssh").symlink_to(vault / "ssh")

    assert refused("~/.ssh")
    assert refused(str(vault / "ssh"))
    assert refused(str(vault))


def test_a_kde_directory_that_is_a_link_protects_the_wallet_it_leads_to(
    home: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "kde-elsewhere"
    (elsewhere / "share" / "apps" / "kwallet").mkdir(parents=True)
    (home / ".kde5").symlink_to(elsewhere)

    assert refused(str(elsewhere / "share" / "apps" / "kwallet"))


def test_granted_directories_are_not_scanned(home: Path) -> None:
    (home / ".ssh").mkdir()
    (home / "work").mkdir()
    (home / "work" / "keys").symlink_to(home / ".ssh")

    assert policy().problem("~/work") is None


# --- the Agent's own folders ----------------------------------------------------------------

EXCEPTIONS = ["~/.claude/skills", "~/.claude/plugins/cache", "~/.claude/plugins/marketplaces"]


@pytest.mark.parametrize("path", EXCEPTIONS)
def test_the_agents_skills_and_plugins_are_allowed(home: Path, path: str) -> None:
    assert policy().problem(path) is None
    assert policy().problem(f"{path}/one/of/them") is None


@pytest.mark.parametrize(
    "path",
    ["~/.claude", "~/.claude/plugins", "~/.claude/projects", "~/.claude/skills-old"],
)
def test_the_rest_of_the_agents_directory_is_refused(home: Path, path: str) -> None:
    assert refused(path)


@pytest.mark.parametrize("target", [".ssh", ".claude", ".claude/projects", "."])
def test_a_link_from_skills_to_a_protected_place_is_refused(home: Path, target: str) -> None:
    (home / ".claude" / "projects").mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / ".claude" / "skills").symlink_to(home / target)

    assert refused("~/.claude/skills")


def test_a_link_inside_skills_to_a_protected_place_is_refused(home: Path) -> None:
    (home / ".claude" / "skills").mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / ".claude" / "skills" / "mine").symlink_to(home / ".ssh")

    assert refused("~/.claude/skills/mine")


def test_skills_linked_to_an_unprotected_directory_is_allowed(home: Path) -> None:
    (home / "dotfiles" / "skills").mkdir(parents=True)
    (home / ".claude").mkdir()
    (home / ".claude" / "skills").symlink_to(home / "dotfiles" / "skills")

    assert policy().problem("~/.claude/skills") is None


def test_the_agents_directory_may_itself_be_a_link(home: Path) -> None:
    real = home / "dotfiles" / "claude"
    (real / "skills").mkdir(parents=True)
    (home / ".claude").symlink_to(real)

    assert policy().problem("~/.claude/skills") is None
    assert policy().problem(str(real / "skills")) is None
    assert refused(str(real))
    assert refused("~/dotfiles")


def test_an_exception_lifts_no_other_protection(home: Path) -> None:
    database = home / ".claude" / "skills" / "mine" / "cdeck.db"

    assert policy(str(database)).problem("~/.claude/skills") is not None


# --- what the XDG variables move, and cdeck's own files -------------------------------------


@pytest.mark.parametrize(
    ("variable", "name"),
    [
        ("XDG_CONFIG_HOME", "gcloud"),
        ("XDG_CONFIG_HOME", "gh"),
        ("XDG_CONFIG_HOME", "git/credentials"),
        ("XDG_CONFIG_HOME", "google-chrome"),
        ("XDG_CONFIG_HOME", "chromium"),
        ("XDG_CONFIG_HOME", "mozilla"),
        ("XDG_CONFIG_HOME", "cdeck"),
        ("XDG_DATA_HOME", "keyrings"),
        ("XDG_DATA_HOME", "kwalletd"),
        ("XDG_DATA_HOME", "cdeck"),
    ],
)
def test_what_xdg_moves_is_protected_where_it_is_moved_to_and_by_default(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str, name: str
) -> None:
    moved = tmp_path / "moved"
    monkeypatch.setenv(variable, str(moved))
    default = "~/.config" if variable == "XDG_CONFIG_HOME" else "~/.local/share"

    assert refused(str(moved / name))
    assert refused(str(moved))
    assert refused(f"{default}/{name}")


def test_a_relative_xdg_value_moves_nothing(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    monkeypatch.chdir(home)

    assert policy().problem("~/relative/gh") is None
    assert refused("~/.config/gh")


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_the_database_file_and_its_side_files_are_protected(
    home: Path, tmp_path: Path, suffix: str
) -> None:
    database = tmp_path / "db" / "cdeck.db"
    check = policy(str(database))

    assert check.problem(f"{database}{suffix}") is not None
    assert check.problem(str(database.parent)) is not None
    assert check.problem(str(database.parent / "other")) is None


def test_the_side_files_of_a_linked_database_are_protected_where_it_is(
    home: Path, tmp_path: Path
) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (real / "data.db").touch()
    (tmp_path / "cdeck.db").symlink_to(real / "data.db")

    check = policy(str(tmp_path / "cdeck.db"))

    assert check.problem(str(real / "data.db-wal")) is not None


# SQLAlchemy warns of `mode=memory`, which is tried here only to be read right.
@pytest.mark.filterwarnings("ignore:Selection of the SingletonThreadPool")
@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("sqlite:////var/lib/cdeck.db", "/var/lib/cdeck.db"),
        ("sqlite:///./cdeck.db", "{cwd}/cdeck.db"),
        ("sqlite:///file:cdeck.db?uri=true", "{cwd}/cdeck.db"),
        ("sqlite://", None),
        ("sqlite:///:memory:", None),
        ("sqlite:///file:shared?mode=memory&uri=true", None),
    ],
)
def test_the_database_file_is_the_one_the_url_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, url: str, expected: str | None
) -> None:
    monkeypatch.chdir(tmp_path)

    found = database_file(make_engine(url))

    assert found == (expected and expected.format(cwd=tmp_path))


# --- runtime directories --------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/tmp", "/tmp/x", "/run", "/run/user/1000/bus", "/"])
def test_the_runtime_directories_are_protected_unless_told_otherwise(home: Path, path: str) -> None:
    check = ReadPathPolicy(database_file=None, agent_paths={})

    assert check.problem(path) is not None


# --- Codex's own places (ADR-0030) ---------------------------------------------------------


def codex_policy() -> ReadPathPolicy:
    return ReadPathPolicy(
        database_file=None,
        agent_paths=CodexStepAdapter().credential_paths,
        runtime_paths=("/run",),
    )


@pytest.mark.parametrize(
    "path",
    ["~/.codex", "~/.codex/auth.json", "~/.codex/sessions", "~/.codex/config.toml", "~/.codex/.."],
)
def test_codexs_login_and_conversations_are_refused(home: Path, path: str) -> None:
    assert codex_policy().problem(path) is not None


@pytest.mark.parametrize("path", ["~/.codex/skills", "~/.codex/plugins/cache", "~/.codex/skills/x"])
def test_codexs_skills_and_plugin_cache_may_be_read(home: Path, path: str) -> None:
    assert codex_policy().problem(path) is None


@pytest.mark.parametrize("path", ["~/.codex/plugins", "~/.codex/skills-old"])
def test_an_exception_of_codex_lifts_nothing_beside_it(home: Path, path: str) -> None:
    assert codex_policy().problem(path) is not None


def test_a_codex_home_elsewhere_is_refused_too(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEX_HOME", str(home / "elsewhere"))

    assert codex_policy().problem("~/elsewhere/auth.json") is not None
    assert codex_policy().problem("~/elsewhere/skills") is None


def test_a_codex_home_that_is_the_default_one_is_not_listed_twice(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    monkeypatch.setenv("HOME", str(home))

    assert list(CodexStepAdapter().credential_paths) == ["~/.codex"]
    assert codex_policy().problem("~/.codex/auth.json") is not None
