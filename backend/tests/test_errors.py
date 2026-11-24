import pytest
from fastapi.testclient import TestClient

from cdeck.board import InvalidInput, NotFound, RuleViolation


@pytest.mark.parametrize(
    ("error", "status"),
    [(RuleViolation, 409), (InvalidInput, 422), (NotFound, 404)],
)
def test_domain_errors_map_to_status_and_reason(
    client: TestClient, error: type[Exception], status: int
) -> None:
    @client.app.get("/api/_raise")
    def raise_error() -> None:
        raise error("some_reason", "Something went wrong", extra="payload")

    response = client.get("/api/_raise")

    assert response.status_code == status
    assert response.json() == {
        "reason": "some_reason",
        "message": "Something went wrong",
        "extra": "payload",
    }
