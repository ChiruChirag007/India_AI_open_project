import asyncio

from app.agent.genie import ChatSession, _run_genie
from app.agent.interpretation import Interpretation


def test_vague_simple_search_asks_before_showing_dishes(monkeypatch):
    session = ChatSession()
    parsed = Interpretation(
        language="english",
        intent="simple_search",
        presentation="recommend",
        english_text="something nice",
    )
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.interpretation.interpret", lambda _: parsed)

    def unexpected_search(*args, **kwargs):
        raise AssertionError("A vague request must clarify before searching.")

    monkeypatch.setattr("app.agent.genie.search_options", unexpected_search)

    async def collect():
        return [event async for event in _run_genie("user", "session", "something nice")]

    events = asyncio.run(collect())

    assert next(event["text"] for event in events if event["type"] == "delta") == (
        "What kind of food or cuisine are you in the mood for?"
    )
    assert not any(event["type"] in {"tool_start", "recommendations"} for event in events)
