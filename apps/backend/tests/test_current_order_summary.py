import asyncio

from app.agent.genie import ChatSession, _run_genie
from langchain_core.messages import AIMessage


def test_current_order_summary_is_in_chat_and_history(monkeypatch):
    session = ChatSession()
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    def summary(user):
        assert user == "user"
        return {"active": True, "orders": [{
            "id": "order-1", "restaurant_name": "Kitchen", "status": "PREPARING",
            "total_paise": 18400, "items": [{"dish_name": "Dosa", "quantity": 2,
                                             "unit_price_paise": 9200}],
        }]}
    monkeypatch.setattr("app.agent.genie.service.current_order_summary", summary)
    async def run():
        return [e async for e in _run_genie("user", "session", "tell me about my current order..")]
    events = asyncio.run(run())
    reply = next(e["text"] for e in events if e["type"] == "delta")
    assert "Kitchen" in reply and "2 × Dosa" in reply and "₹184.00" in reply
    assert isinstance(session.messages[-1], AIMessage)
    assert session.messages[-1].content == reply
    assert any(e["type"] == "order_selected" for e in events)


def test_no_placed_order_is_explained(monkeypatch):
    session = ChatSession(hinglish=True)
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.service.current_order_summary",
                        lambda _: {"orders": [], "active": False})
    monkeypatch.setattr("app.agent.genie.service.get_cart", lambda _: {"items": [], "total_paise": 0})
    async def run():
        return [e async for e in _run_genie("user", "session", "current order")]
    reply = next(e["text"] for e in asyncio.run(run()) if e["type"] == "delta")
    assert "placed order nahi" in reply
