import asyncio
from datetime import datetime, timezone

import pytest
from langchain_core.messages import AIMessage

from app.agent.genie import ChatSession, _run_genie
from app.agent.order_insights import order_insight_request


@pytest.mark.parametrize(("text", "intent"), [
    ("can you tell me about my previous order..", "order_history"),
    ("Show me my order history", "order_history"),
    ("What did I order last time?", "order_history"),
    ("tell me my frequent order", "frequent_orders"),
    ("What do I order most?", "frequent_orders"),
    ("cancel my previous order", None),
    ("tell me about my friend's previous order", None),
    ("suggest dishes under 500", None),
])
def test_insight_routing(text, intent):
    assert order_insight_request(text) == intent


def run_chat(text):
    async def collect():
        return [event async for event in _run_genie("owner", "session", text)]
    return asyncio.run(collect())


def test_previous_order_summary_is_saved_and_scoped(monkeypatch):
    session = ChatSession()
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    def history(user, *, limit):
        assert user == "owner" and limit == 1
        return {"orders": [{"id": "abc", "restaurant_name": "Kitchen", "status": "DELIVERED",
            "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc), "total_paise": 18400,
            "items": [{"dish_name": "Dosa", "quantity": 2}]}], "next_offset": None}
    monkeypatch.setattr("app.agent.genie.service.recent_order_details", history)
    events = run_chat("can you tell me about my previous order..")
    reply = next(e["text"] for e in events if e["type"] == "delta")
    assert "Kitchen" in reply and "2 × Dosa" in reply and "₹184.00" in reply
    assert isinstance(session.messages[-1], AIMessage)
    assert session.messages[-1].content == reply
    assert any(e["type"] == "order_history" for e in events)


def test_frequent_order_uses_authenticated_user_and_handles_empty(monkeypatch):
    session = ChatSession(pending_preview={"confirmation_id": "old"})
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    def frequent(user):
        assert user == "owner"
        return [{"dish_name": "Dosa", "restaurant_name": "Kitchen", "order_count": 3}]
    monkeypatch.setattr("app.agent.genie.service.frequent_dishes", frequent)
    events = run_chat("tell me my frequent order")
    assert "Dosa · Kitchen · 3 orders" in next(e["text"] for e in events if e["type"] == "delta")
    assert session.pending_preview is None
    monkeypatch.setattr("app.agent.genie.service.frequent_dishes", lambda _: [])
    events = run_chat("tell me my frequent order")
    assert "no non-cancelled orders" in next(e["text"] for e in events if e["type"] == "delta")


def test_unspecified_order_summarizes_active_order(monkeypatch):
    session = ChatSession()
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.service.current_order_summary", lambda user: {
        "active": True, "orders": [{"id": "abc", "restaurant_name": "Kitchen",
        "status": "PREPARING", "total_paise": 9200,
        "items": [{"dish_name": "Dosa", "quantity": 1, "unit_price_paise": 9200}]}],
    })
    events = run_chat("Can you tell me about my order?")
    assert "Kitchen" in next(e["text"] for e in events if e["type"] == "delta")
