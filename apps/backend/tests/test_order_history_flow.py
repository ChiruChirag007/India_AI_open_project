import asyncio

from app.agent.genie import ChatSession, _run_genie, translated_broad_search
from app.agent.interpretation import Interpretation


def test_hinglish_broad_search_returns_cards(monkeypatch):
    parsed = Interpretation(language="hinglish", intent="other", diet="nonveg",
                            budget_rupees=500,
                            english_text="Can you show me any nonveg items within a budget of 500 rupees?")
    assert translated_broad_search(parsed)
    session = ChatSession()
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.interpretation.interpret", lambda _: parsed)
    monkeypatch.setattr("app.agent.genie.search_options", lambda *a, **kw: {
        "dishes": [{"id": "D0001"}, {"id": "D0002"}], "total": 2, "next_offset": None,
    })
    async def collect():
        return [event async for event in _run_genie("user", "session", "kya aap 500 budget Mein Koi nonveg item dikha sakte ho")]
    events = asyncio.run(collect())
    assert len(next(e for e in events if e["type"] == "recommendations")["data"]) == 2


def test_cancel_order_shows_history_without_touching_cart(monkeypatch):
    session = ChatSession(pending_preview={"confirmation_id": "old"})
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.service.list_orders", lambda user: {
        "orders": [{"id": "first"}, {"id": "second"}], "next_offset": None,
    })
    def forbidden(*args, **kwargs):
        raise AssertionError("Must not modify cart or cancel an ambiguous order")
    monkeypatch.setattr("app.agent.genie.service.get_cart", forbidden)
    monkeypatch.setattr("app.agent.genie.service.cancel_order", forbidden)
    async def collect():
        return [event async for event in _run_genie("user", "session", "cancel order")]
    events = asyncio.run(collect())
    assert len(next(e for e in events if e["type"] == "order_history")["data"]["orders"]) == 2
    assert session.pending_preview is None


def test_track_id_selects_only_owned_order(monkeypatch):
    order_id = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: ChatSession())
    def track(user, order):
        assert user == "user" and order == order_id
        return {"id": order, "status": "PLACED", "total_paise": 10000}
    monkeypatch.setattr("app.agent.genie.service.track_order", track)
    async def collect():
        return [event async for event in _run_genie("user", "session", f"track order {order_id}")]
    assert next(e for e in asyncio.run(collect()) if e["type"] == "order_selected")["data"]["id"] == order_id
