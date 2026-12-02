from conftest import APIClient


def test_health_returns_ok(client: APIClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ok"
