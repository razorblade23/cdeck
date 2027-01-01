"""Which paths a Grant's `read` may name (ADR-0013): none that is a protected location, is inside
one or contains one. Protected are the places known to hold credentials, cdeck's own files and the
runtime directories. Nothing else is looked for: granted directories are not scanned.

A path is judged as written and as its symlinks resolve now, with `..` taken both ways, against
each protected location as written and resolved, whether or not either exists. So an answer can
change as links do, which is why a path is checked again when a Step is about to use it.
"""

import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any

from cdeck.data_dir import config_directory, data_directory

# What other programs, and cdeck by default, keep in the home. A component `.kde*` stands for
# every one that starts with `.kde`.
_HOME_LOCATIONS = (
    # keys and keyrings
    "~/.ssh",
    "~/.gnupg",
    "~/.password-store",
    "~/.local/share/keyrings",
    "~/.local/share/kwalletd",
    "~/.gnome2/keyrings",
    "~/.kde*/share/apps/kwallet",
    # cloud and containers
    "~/.aws",
    "~/.azure",
    "~/.config/gcloud",
    "~/.kube",
    "~/.docker",
    # tool logins
    "~/.config/gh",
    "~/.netrc",
    "~/.git-credentials",
    "~/.config/git/credentials",
    "~/.npmrc",
    "~/.pypirc",
    "~/.cargo/credentials",
    "~/.cargo/credentials.toml",
    # browser profiles: Firefox, Chrome and Chromium, with their Snap and Flatpak places
    "~/.mozilla/firefox",
    "~/.config/mozilla",
    "~/snap/firefox/common/.mozilla/firefox",
    "~/snap/firefox/common/.config/mozilla",
    "~/.var/app/org.mozilla.firefox/.mozilla/firefox",
    "~/.var/app/org.mozilla.firefox/config/mozilla",
    "~/.config/google-chrome",
    "~/.config/google-chrome-beta",
    "~/.config/google-chrome-unstable",
    *(
        f"~/.var/app/{app}/config/google-chrome{channel}"
        for app in ("com.google.Chrome", "com.google.ChromeDev")
        for channel in ("", "-beta", "-unstable")
    ),
    "~/.config/chromium",
    "~/snap/chromium/common/chromium",
    "~/.var/app/org.chromium.Chromium/config/chromium",
    # cdeck's own, where nothing moves them
    "~/.config/cdeck",
    "~/.local/share/cdeck",
)
# The directories of the home that a variable of the XDG specification can move.
_MOVABLE = (("~/.config/", "XDG_CONFIG_HOME"), ("~/.local/share/", "XDG_DATA_HOME"))
RUNTIME_PATHS = ("/run", "/tmp")
_DATABASE_SUFFIXES = ("", "-wal", "-shm", "-journal")
_GLOB_CHARACTERS = frozenset("*?[]{}")
_KDE = ".kde*"

Parts = tuple[str, ...]


@dataclass(frozen=True)
class RefusedPath:
    """A read path of a Grant that no Step may be given."""

    grant: str
    index: int  # in the Grant's `read`
    message: str  # why, naming both


@dataclass(frozen=True)
class _Protected:
    name: str  # what a refusal calls it
    forms: frozenset[Parts]  # as written and resolved
    allowed: frozenset[Parts]  # what inside it may be read all the same


@dataclass(frozen=True)
class ReadPathPolicy:
    """What a read path is held to. The environment and the filesystem are read at each check."""

    database_file: str | None  # the one cdeck runs with, or None for a database in memory
    # The Agent's own places that hold credentials, each with what inside it may be read.
    agent_paths: Mapping[str, Sequence[str]]
    runtime_paths: Sequence[str] = RUNTIME_PATHS

    def problem(self, path: str) -> str | None:
        """Why a Step may not be given this path, as written in the file, or None if it may."""
        return self._problem(path, self._locations)

    def _problem(self, path: str, locations: Callable[[], list["_Protected"]]) -> str | None:
        if not (path == "~" or path.startswith(("~/", "/"))):
            return "it must be an absolute path, `~` or start with `~/`."
        if _GLOB_CHARACTERS.intersection(path):
            return "it may not use the glob characters `* ? [ ] { }`."
        forms = _forms(os.path.expanduser(path))
        if forms is None:
            return "it can't be resolved."
        for protected in locations():
            for form in forms:
                if any(form[: len(root)] == root for root in protected.allowed):
                    continue
                if any(_overlap(form, location) for location in protected.forms):
                    return f"it is, is inside or contains {protected.name!r}, which is protected."
        return None

    def grants_problem(self, grants: Mapping[str, Any], names: Iterable[str]) -> str | None:
        """What is refused among the read paths of these Grants, in words naming both, or None."""
        refused = self.refused_grant(grants, names)
        return None if refused is None else refused.message

    def refused_grant(self, grants: Mapping[str, Any], names: Iterable[str]) -> RefusedPath | None:
        """The first read path refused among these Grants, or None."""
        # Resolved once for all the paths of this check, being most of what it costs.
        locations = cache(self._locations)
        for name in names:
            for index, path in enumerate(grants.get(name, {}).get("read", [])):
                if (problem := self._problem(path, locations)) is not None:
                    message = f"Grant {name!r} may not read {path!r}: {problem}"
                    return RefusedPath(name, index, message)
        return None

    def _locations(self) -> list[_Protected]:
        locations = [*_HOME_LOCATIONS, *_kde_wallets()]
        for prefix, variable in _MOVABLE:
            moved = os.environ.get(variable, "")
            if os.path.isabs(moved):  # unset, or a value the specification says to ignore
                locations += [
                    os.path.join(moved, location.removeprefix(prefix))
                    for location in _HOME_LOCATIONS
                    if location.startswith(prefix)
                ]
        locations += [*self.runtime_paths, str(config_directory()), data_directory()]
        if self.database_file is not None:
            # SQLite names its side files after the file a link leads to.
            for file in (self.database_file, os.path.realpath(self.database_file)):
                locations += [file + suffix for suffix in _DATABASE_SUFFIXES]
        protected = [_protected(location) for location in locations]
        protected += [_protected(path, allowed) for path, allowed in self.agent_paths.items()]
        return protected


def _protected(location: str, allowed: Sequence[str] = ()) -> _Protected:
    expanded = os.path.expanduser(location)
    # An exception is not itself resolved: a link there must not allow what it leads to. It is
    # taken as written, and under what the protected directory resolves to.
    roots = (expanded, os.path.realpath(expanded)) if allowed else ()
    return _Protected(
        location,
        # Joined to the cwd so that a relative `HOME` can't leave a location without any form.
        _forms(os.path.join(os.getcwd(), expanded)) or frozenset(),
        frozenset(_parts(os.path.join(root, name)) for root in roots for name in allowed),
    )


def _forms(path: str) -> frozenset[Parts] | None:
    """An absolute path as written, normalized as text, and as its links resolve; None if it is
    not one or can't be resolved. Links are resolved twice, as programs differ on a `..` after a
    link: some follow the link first, others drop the two as text.
    """
    if not os.path.isabs(path) or "\0" in path:
        return None
    try:
        # Once where the two are the same text, which most are.
        resolved = [os.path.realpath(form) for form in {path, os.path.normpath(path)}]
    except (OSError, ValueError):
        return None
    return frozenset(_parts(form) for form in (path, *resolved))


def _parts(path: str) -> Parts:
    # `normpath` keeps a leading `//`, which Linux reads as `/`.
    normal = "/" + os.path.normpath(path).lstrip("/")
    return ("/", *(part for part in normal.split("/") if part))


def _overlap(path: Parts, protected: Parts) -> bool:
    """Whether one of the two is the other or is inside it, by whole components."""
    return all(
        part == wanted or (wanted == _KDE and part.startswith(".kde"))
        for part, wanted in zip(path, protected, strict=False)
    )


def _kde_wallets() -> list[str]:
    """The wallet directory of each `.kde*` there is, any of which may be a link or hold one."""
    try:
        names = os.listdir(os.path.expanduser("~"))
    except OSError:
        return []
    return [f"~/{name}/share/apps/kwallet" for name in names if name.startswith(".kde")]
