"""A Grant's `domains` may name an `IP:port`, and a malformed one is refused (ADR-0057)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from workflow_helpers import write_workflow

pytestmark = pytest.mark.usefixtures("web_project")

FILE = """\
version: 1
name: Net
projects: [web]
grants:
  net: {{domains: ['{domain}']}}
steps:
  - id: ask
    type: gate
    message: Go?
    answers: [go]
"""


def error_of(client: TestClient, workflows: Path, domain: str) -> str | None:
    write_workflow(workflows, "net", FILE, domain=domain)
    return client.get("/api/workflow-files/net").json()["error"]


@pytest.mark.parametrize(
    "domain",
    [
        "172.18.0.5:8080",
        "127.0.0.1:1",
        "10.0.0.2:65535",
        "example.com",
        "*.example.com",
        "10.0.0.2",
    ],
)
def test_a_domain_or_an_ip_with_a_port_is_accepted(
    client: TestClient, workflows: Path, domain: str
):
    assert error_of(client, workflows, domain) is None


@pytest.mark.parametrize(
    "domain",
    [
        "172.18.0.5:0",
        "172.18.0.5:65536",
        "172.18.0.5:http",
        "172.18.0.5:",
        "172.18.0.256:80",
        "172.18.0:80",
        "example.com:80",
        "172.18.0.5:8080:1",
    ],
)
def test_a_malformed_ip_and_port_is_refused_with_a_message(
    client: TestClient, workflows: Path, domain: str
):
    error = error_of(client, workflows, domain)

    assert error and f"'{domain}'" in error and "IP:port" in error
