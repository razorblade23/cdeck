"""Where cdeck is. A Session of cdeck is told in `CDECK_URL`, as the port is configurable; without
it the command goes to cdeck's configured port on this machine.
"""

from collections.abc import Mapping

from cdeck.cli.errors import CliError

DEFAULT_PORT = 8420


def cdeck_url(env: Mapping[str, str]) -> str:
    """The address of cdeck, without a trailing slash."""
    given = env.get("CDECK_URL", "").strip()
    if given:
        if not given.startswith(("http://", "https://")):
            raise CliError(
                f"CDECK_URL is {given!r}, which is not an address. "
                "Set it like http://127.0.0.1:8420, or unset it."
            )
        return given.rstrip("/")
    port = env.get("CDECK_PORT", "").strip() or str(DEFAULT_PORT)
    if not port.isdigit():
        raise CliError(f"CDECK_PORT is {port!r}, which is not a port number. Fix it or unset it.")
    return f"http://127.0.0.1:{port}"
