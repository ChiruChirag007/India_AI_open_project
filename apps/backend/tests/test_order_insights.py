import asyncio
from datetime import datetime, timezone

import pytest
from langchain_core.messages import AIMessage

from app.agent.genie import ChatSession, _run_genie
from app.agent.interpretation import Interpretation
from app.agent.order_insights import frequent_dish_add_index, order_insight_request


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


@pytest.mark.parametrize(("text", "index"), [
    ("1st wala add to cart kardo", 0),
    ("pehla wala cart mein add kar do", 0),
    ("add the second one to my cart", 1),
    ("3rd dish add kar do to my cart", 2),
    ("0th wala add to cart kardo", -1),
    ("add a dish to my cart", None),
])
def test_frequent_dish_add_index(text, index):
    assert frequent_dish_add_index(text) == index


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


def test_ordinal_followup_adds_the_selected_frequent_dish_without_model(monkeypatch):
    session = ChatSession()
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    parsed = Interpretation(
        language="hinglish", intent="frequent_orders",
        english_text="Tell me my most ordered dishes",
    )
    interpretation_calls = []
    monkeypatch.setattr(
        "app.agent.genie.interpretation.interpret",
        lambda _: interpretation_calls.append(True) or parsed,
    )
    monkeypatch.setattr("app.agent.genie.service.frequent_dishes", lambda _: [
        {"dish_id": "D12345", "dish_name": "Chicken Kathi Roll (Combo)",
         "restaurant_name": "Urban Co 37", "order_count": 4},
        {"dish_id": "D12346", "dish_name": "Chettinad Chicken (Special)",
         "restaurant_name": "Chaat Hub 1", "order_count": 3},
    ])
    add_calls = []

    def add_item(user_id, dish_id, quantity, **restrictions):
        add_calls.append((user_id, dish_id, quantity, restrictions))
        return {"items": [{"dish_id": dish_id}], "total_paise": 25000}

    monkeypatch.setattr("app.agent.genie.service.add_item", add_item)

    async def collect():
        first = [event async for event in _run_genie(
            "owner", "session", "Mera sabse zyada order kiya hua dish batao,"
        )]
        second = [event async for event in _run_genie(
            "owner", "session", "1st wala add to cart kardo"
        )]
        return first, second

    first, second = asyncio.run(collect())

    assert "Chicken Kathi Roll (Combo) · Urban Co 37 · 4 orders" in next(
        event["text"] for event in first if event["type"] == "delta"
    )
    assert add_calls == [("owner", "D12345", 1, {
        "extra_allergens": (), "required_diets": (),
    })]
    assert next(event["text"] for event in second if event["type"] == "delta").startswith(
        "Chicken Kathi Roll (Combo) cart mein add ho gaya."
    )
    assert any(event["type"] == "cart" for event in second)
    assert interpretation_calls == [True]
    assert session.awaiting_preview


def test_ordinal_followup_does_not_use_a_stale_frequent_list(monkeypatch):
    session = ChatSession(
        messages=[AIMessage(content="An intervening turn")],
        last_frequent_dishes=[{"dish_id": "D12345", "dish_name": "Dosa"}],
        last_frequent_dishes_after_messages=0,
    )
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr(
        "app.agent.genie.service.add_item",
        lambda *_args, **_kwargs: pytest.fail("A stale list item must not be added."),
    )

    events = run_chat("1st wala add to cart kardo")

    assert "ask for your most ordered dishes again" in next(
        event["text"] for event in events if event["type"] == "delta"
    )
    assert not any(event["type"] == "tool_start" for event in events)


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
