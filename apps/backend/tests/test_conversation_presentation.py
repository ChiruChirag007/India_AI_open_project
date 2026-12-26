import asyncio

from app.agent.genie import ChatSession, _run_genie, translated_broad_search
from app.agent.interpretation import Interpretation


def collect(text):
    async def run():
        return [e async for e in _run_genie("user", "session", text)]
    return asyncio.run(run())


def test_hinglish_suggestions_use_cards_and_requested_sort(monkeypatch):
    session = ChatSession()
    parsed = Interpretation(language="hinglish", intent="other", diet="nonveg",
                            budget_rupees=500, presentation="recommend", sort_by="price",
                            english_text="I want non-veg items under 500 rupees")
    assert translated_broad_search(parsed)
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.interpretation.interpret", lambda _: parsed)
    def search(*args, **kwargs):
        assert args[2:] == ("nonveg", 500)
        assert kwargs["sort_by"] == "price"
        return {"dishes": [{"id": "D0001"}, {"id": "D0002"}], "total": 2, "next_offset": None}
    monkeypatch.setattr("app.agent.genie.search_options", search)
    events = collect("Mere ko 500 andar non-veg item suggest karo")
    cards = next(e for e in events if e["type"] == "recommendations")
    assert cards["presentation"] == "recommend" and cards["sort_by"] == "price"
    reply = next(e["text"] for e in events if e["type"] == "delta")
    assert "price" in reply and "|" not in reply


def test_preview_uses_conversation_language(monkeypatch):
    session = ChatSession(hinglish=True)
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.service.create_preview", lambda *a, **kw: {
        "confirmation_id": "token", "total_paise": 36800, "items": [],
    })
    events = collect("preview my order")
    assert any(e["type"] == "preview" for e in events)
    reply = next(e["text"] for e in events if e["type"] == "delta")
    assert "check karke" in reply and "|" not in reply
