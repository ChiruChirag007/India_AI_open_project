from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.commerce import commerce_router
from app.commerce import service
from app.commerce.domain import CommerceError


def test_commerce_routes_use_service(monkeypatch):
    app = FastAPI()
    app.include_router(commerce_router(lambda: "test-profile"))
    client = TestClient(app)
    monkeypatch.setattr(service, "add_item",
                        lambda user, dish, qty: {"user": user, "dish": dish, "quantity": qty})
    monkeypatch.setattr(service, "get_cart", lambda user: {"items": []})
    monkeypatch.setattr(service, "set_quantity", lambda user, dish, qty: {"quantity": qty})
    monkeypatch.setattr(service, "create_preview", lambda user: {"confirmation_id": "preview"})
    monkeypatch.setattr(service, "submit_order",
                        lambda user, token, **flags: {"status": "PLACED", **flags})
    monkeypatch.setattr(service, "track_order", lambda user, order: {"status": "PLACED"})
    monkeypatch.setattr(service, "cancel_order", lambda user, order: {"status": "CANCELLED"})
    order_id = "00000000-0000-0000-0000-000000000001"
    assert client.post("/api/cart/items", json={"dish_id": "D0001"}).json()["user"] == "test-profile"
    assert client.get("/api/cart").status_code == 200
    assert client.patch("/api/cart/items/D0001", json={"quantity": 0}).json()["quantity"] == 0
    assert client.post("/api/orders/preview").json()["confirmation_id"] == "preview"
    result = client.post("/api/orders", json={"confirmation_id": order_id, "confirmed": True})
    assert result.status_code == 201
    assert result.json()["confirmed"] is True
    assert client.get(f"/api/orders/{order_id}").status_code == 200
    assert client.post(f"/api/orders/{order_id}/cancel").json()["status"] == "CANCELLED"


def test_commerce_route_errors(monkeypatch):
    app = FastAPI()
    app.include_router(commerce_router(lambda: "test-profile"))
    client = TestClient(app)
    assert client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 0}).status_code == 422
    assert client.post("/api/orders", json={}).status_code == 422

    def reject(*args):
        raise CommerceError("Dish contains an excluded allergen")

    monkeypatch.setattr(service, "add_item", reject)
    response = client.post("/api/cart/items", json={"dish_id": "D0001"})
    assert response.status_code == 409
    assert "allergen" in response.json()["detail"]


def test_tracking_stream_checks_ownership_and_stops_at_terminal(monkeypatch):
    app = FastAPI()
    app.include_router(commerce_router(lambda: "test-profile"))
    client = TestClient(app)
    order_id = "00000000-0000-0000-0000-000000000001"
    def track(user, order):
        assert user == "test-profile"
        return {"status": "DELIVERED", "events": []}
    monkeypatch.setattr(service, "track_order", track)
    response = client.get(f"/api/orders/{order_id}/events")
    assert response.status_code == 200
    assert '"status": "DELIVERED"' in response.text
    def missing(*args):
        raise CommerceError("Order not found")
    monkeypatch.setattr(service, "track_order", missing)
    assert client.get(f"/api/orders/{order_id}/events").status_code == 404


def test_tracking_stream_emits_status_changes(monkeypatch):
    import importlib
    commerce_api = importlib.import_module("app.api.commerce")
    monkeypatch.setattr(commerce_api, "TRACKING_INTERVAL_SECONDS", 0)
    statuses = iter(["PLACED", "ACCEPTED", "DELIVERED"])
    monkeypatch.setattr(service, "track_order", lambda *_: {"status": next(statuses), "events": []})
    app = FastAPI()
    app.include_router(commerce_router(lambda: "test-profile"))
    response = TestClient(app).get("/api/orders/00000000-0000-0000-0000-000000000001/events")
    assert response.text.count("data: ") == 3
    assert all(status in response.text for status in ("PLACED", "ACCEPTED", "DELIVERED"))


def test_history_is_scoped_and_pagination_validated(monkeypatch):
    app = FastAPI()
    app.include_router(commerce_router(lambda: "test-profile"))
    def history(user, *, limit, offset):
        assert user == "test-profile" and limit == 2 and offset == 4
        return {"orders": [], "next_offset": None}
    monkeypatch.setattr(service, "list_orders", history)
    client = TestClient(app)
    assert client.get("/api/orders?limit=2&offset=4").json()["orders"] == []
    assert client.get("/api/orders?limit=101").status_code == 422
