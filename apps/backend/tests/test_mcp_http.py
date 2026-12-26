from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.commerce.domain import Profile
from app.mcp import tools as mcp_tools
from app.mcp.integration import mount_mcp
from app.mcp.server import build_server


def test_mcp_http_lists_tools():
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    # Test-only context. This app never connects to the live database.
    mount_mcp(app, build_server(lambda: "test-profile"))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/health").json() == {"status": "ok"}
        response = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert response.status_code == 200, response.text
        names = {tool["name"] for tool in response.json()["result"]["tools"]}
        assert names == {
            "search_restaurants", "get_menu", "add_to_cart", "view_cart",
            "preview_order", "place_order", "track_order", "cancel_order",
        }


def test_search_restaurants_uses_authenticated_profile(monkeypatch):
    seen = {}

    def get_profile(user_id):
        seen["user_id"] = user_id
        return Profile("Mumbai", "veg")

    def search_for_profile(profile, **filters):
        seen["profile"] = profile
        seen["filters"] = filters
        return {"restaurants": []}

    monkeypatch.setattr(mcp_tools.service, "get_profile", get_profile)
    monkeypatch.setattr(mcp_tools, "search_for_profile", search_for_profile)

    app = FastAPI()
    mount_mcp(app, build_server(lambda: "test-profile"))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "search_restaurants", "arguments": {}},
            },
        )

    assert response.status_code == 200, response.text
    assert not response.json()["result"].get("isError", False)
    assert seen == {"user_id": "test-profile", "profile": Profile("Mumbai", "veg"),
                    "filters": {"cuisine": None, "max_price": None, "min_rating": 0,
                                "max_eta": None, "lat": None, "lng": None}}
