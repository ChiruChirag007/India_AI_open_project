import asyncio
from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from app.agent.genie import ChatSession, _run_genie
from app.agent.smart_reorder import reorder_request
from app.commerce import service
from app.commerce.domain import Cart, CommerceError, Dish, Profile, Restaurant


@pytest.mark.parametrize(("text", "mode"), [
    ("Order my usual food again", "usual"),
    ("Reorder my last order", "last"),
    ("Mera pichla order dobara add kar do", "last"),
    ("Don't reorder my last order", None),
    ("Tell me my frequent order", None),
])
def test_reorder_routing(text, mode):
    assert reorder_request(text) == mode


def chat(text):
    async def collect():
        return [event async for event in _run_genie("owner", "session", text)]
    return asyncio.run(collect())


def test_reorder_requires_separate_consent(monkeypatch):
    session = ChatSession()
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr(service, "reorder_selection", lambda user, mode: [{"dish_id": "D1", "quantity": 1}])
    plan = {"restaurant_name": "Kitchen", "items": [{"dish_id": "D1", "name": "Dosa",
        "quantity": 1, "unit_price_paise": 9200}], "cart_after": {"total_paise": 9200}, "budget_paise": 50000}
    monkeypatch.setattr(service, "prepare_reorder", lambda *a, **kw: plan)
    commit = MagicMock(return_value={"items": [{"dish_id": "D1"}], "total_paise": 9200})
    monkeypatch.setattr(service, "commit_reorder", commit)
    events = chat("Order my usual food again")
    assert "Reply yes" in next(e["text"] for e in events if e["type"] == "delta")
    commit.assert_not_called()
    events = chat("yes")
    commit.assert_called_once()
    assert commit.call_args.args[:2] == ("owner", plan)
    assert any(e["type"] == "cart" for e in events)
    assert session.pending_preview is None and session.awaiting_preview


def test_reorder_decline_and_expiry_do_not_commit(monkeypatch):
    session = ChatSession(pending_reorder={"plan": {}, "expires_at": 0})
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    commit = MagicMock()
    monkeypatch.setattr(service, "commit_reorder", commit)
    assert any(e["type"] == "error" for e in chat("yes"))
    commit.assert_not_called()
    session.pending_reorder = {"plan": {}, "expires_at": 9999999999}
    assert "unchanged" in next(e["text"] for e in chat("no") if e["type"] == "delta")
    commit.assert_not_called()


def setup_catalog(monkeypatch):
    db = MagicMock()
    connection = MagicMock()
    connection.__enter__.return_value = db
    dish = Dish("D1", "R1", "Dosa", "veg", True, (), 9200, 10)
    restaurant = Restaurant("R1", "Kitchen", "Mumbai", "Indian", 4, True)
    catalog = {dish.id: dish}
    monkeypatch.setattr(service, "connect", lambda: connection)
    monkeypatch.setattr(service, "load_cart", lambda *_: (Profile("Mumbai", "veg", ("peanut",)), "cart", Cart()))
    monkeypatch.setattr(service, "load_menu", lambda *_: catalog)
    monkeypatch.setattr(service, "load_restaurant", lambda *_: restaurant)
    monkeypatch.setattr(service, "save_cart", MagicMock())
    db.execute.return_value.fetchone.return_value = {"default_budget_paise": 50000}
    return db, catalog


def test_reorder_rechecks_price_before_writes(monkeypatch):
    db, catalog = setup_catalog(monkeypatch)
    plan = service.prepare_reorder("owner", [{"dish_id": "D1", "quantity": 2}])
    catalog["D1"] = replace(catalog["D1"], price_paise=10000)
    db.reset_mock()
    with pytest.raises(CommerceError, match="Prices or cart changed"):
        service.commit_reorder("owner", plan)
    assert db.execute.call_count == 1  # Budget read only.
    service.save_cart.assert_not_called()


def test_reorder_rechecks_allergens_and_writes_atomically(monkeypatch):
    db, catalog = setup_catalog(monkeypatch)
    plan = service.prepare_reorder("owner", [{"dish_id": "D1", "quantity": 2}])
    catalog["D1"] = replace(catalog["D1"], allergens=("peanut",))
    with pytest.raises(CommerceError, match="allergen"):
        service.commit_reorder("owner", plan)
    service.save_cart.assert_not_called()
    catalog["D1"] = replace(catalog["D1"], allergens=())
    cart = service.commit_reorder("owner", plan)
    assert cart["total_paise"] == 18400
    service.save_cart.assert_called_once()


def test_reorder_rejects_source_order_cancelled_after_offer(monkeypatch):
    db, _ = setup_catalog(monkeypatch)
    source_is_active = True
    source_cursor = MagicMock()
    budget_cursor = MagicMock()
    budget_cursor.fetchone.return_value = {"default_budget_paise": 50000}

    def execute(query, params=None):
        if "for share" in query:
            source_cursor.fetchone.return_value = {"id": "order-1"} if source_is_active else None
            return source_cursor
        if "default_budget_paise" in query:
            return budget_cursor
        return MagicMock()

    db.execute.side_effect = execute
    plan = service.prepare_reorder("owner", [{
        "dish_id": "D1", "quantity": 2, "source_order_id": "order-1",
    }])
    assert plan["source_order_id"] == "order-1"

    source_is_active = False
    with pytest.raises(CommerceError, match="no longer available"):
        service.commit_reorder("owner", plan)
    service.save_cart.assert_not_called()
