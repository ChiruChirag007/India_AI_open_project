from fastapi.testclient import TestClient

from app.application import create_app
from app import identity


def test_application_composition(monkeypatch):
    # This identity is only for the isolated test application.
    monkeypatch.setattr(
        identity, "user_id_from_access_token", lambda token: "test-profile"
    )
    app = create_app(lambda: "test-profile")
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/health").json() == {"status": "ok"}
        paths = client.get("/openapi.json").json()["paths"]
        assert "/api/cart" in paths
        assert "/api/orders/preview" in paths
        response = client.post(
            "/mcp",
            headers={
                "Accept": "application/json, text/event-stream",
                "Authorization": "Bearer test-token",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert response.status_code == 200
        assert len(response.json()["result"]["tools"]) == 8
