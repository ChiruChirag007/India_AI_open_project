import asyncio

from app.agent.genie import ChatSession, _run_genie


def test_interpretation_failure_is_logged_and_reported_safely(monkeypatch, caplog):
    session = ChatSession()
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)

    def unavailable(_text):
        raise RuntimeError("Gemini quota exhausted")

    monkeypatch.setattr("app.agent.genie.interpretation.interpret", unavailable)

    async def collect():
        return [event async for event in _run_genie("user", "session", "jain food, gluten free")]

    events = asyncio.run(collect())

    assert events == [{
        "type": "error",
        "message": "Gemini language interpretation is unavailable. Check its configuration or quota.",
    }]
    assert "Gemini quota exhausted" in caplog.text
