"""`cdeck workflow templates`: the Starting points, in text and `--json`."""

from cdeck_cli_runner import DEFAULT_ENV, CdeckCli
from fastapi.testclient import TestClient

AGENT = {**DEFAULT_ENV, "CDECK_SESSION_TASK": "999"}


def _ids(client: TestClient) -> list[str]:
    return [p["id"] for p in client.get("/api/starting-points").json()]


def test_lists_each_starting_point_with_description_and_needs(
    cdeck_cli: CdeckCli, client: TestClient
) -> None:
    for env in (None, AGENT):
        text = cdeck_cli.group("workflow", "templates", env=env)
        assert text.code == 0
        lines = text.out.splitlines()
        assert [line.split("  ")[0] for line in lines] == _ids(client)
        assert all("Needs: " in line for line in lines)
    as_json = cdeck_cli.group("workflow", "templates", "--json")
    assert as_json.json() == client.get("/api/starting-points").json()


def test_a_name_prints_its_text(cdeck_cli: CdeckCli, client: TestClient) -> None:
    name = _ids(client)[0]
    served = client.get(f"/api/starting-points/{name}").text

    text = cdeck_cli.group("workflow", "templates", name)
    as_json = cdeck_cli.group("workflow", "templates", name, "--json", env=AGENT)

    assert text.code == 0
    assert text.out.rstrip("\n") == served.rstrip("\n")
    assert as_json.json()["text"] == served
    assert as_json.json()["id"] == name


def test_an_unknown_name_is_refused_in_one_line_listing_the_valid_names(
    cdeck_cli: CdeckCli, client: TestClient
) -> None:
    result = cdeck_cli.group("workflow", "templates", "nope")

    assert result.code == 1
    assert result.out == ""
    assert len(result.err.splitlines()) == 1
    assert all(name in result.err for name in _ids(client))
