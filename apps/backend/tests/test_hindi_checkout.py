import asyncio

from app.agent.genie import ChatSession, _run_genie


def collect(message):
    async def run():
        return [event async for event in _run_genie("user", "session", message)]
    return asyncio.run(run())


def test_hindi_request_previews_then_explicit_confirmation_places(monkeypatch):
    session = ChatSession()
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.service.create_preview", lambda *a, **kw: {
        "confirmation_id": "token", "total_paise": 40800, "items": [],
    })
    calls = []
    def submit(user, token, **flags):
        calls.append((user, token, flags))
        return {"id": "order", "status": "PLACED", "total_paise": 40800}
    monkeypatch.setattr("app.agent.genie.service.submit_order", submit)
    assert any(e["type"] == "preview" for e in collect("Mere cart ka order confirm kar do"))
    assert not calls
    assert any(e["type"] == "order" for e in collect("kar do"))
    assert calls[0][1] == "token" and calls[0][2]["confirmed"] is True


def test_hindi_high_total_requires_distinct_reconfirmation(monkeypatch):
    session = ChatSession(pending_preview={"confirmation_id": "token", "total_paise": 200001})
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    calls = []
    monkeypatch.setattr("app.agent.genie.service.submit_order",
                        lambda *a, **kw: calls.append(kw) or {"id": "order"})
    collect("haan kar do")
    assert session.awaiting_high_confirmation and not calls
    collect("kar do")
    assert not calls
    # Re-enter the second-stage flow after the repeated first confirmation.
    session.pending_preview = {"confirmation_id": "token", "total_paise": 200001}
    session.awaiting_high_confirmation = True
    assert any(e["type"] == "order" for e in collect("high total confirm kar do"))
    assert calls[0]["high_total_reconfirmed"] is True


def test_hindi_confirmation_without_preview_never_places(monkeypatch):
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: ChatSession())
    def forbidden(*a, **kw):
        raise AssertionError("No preview must mean no order")
    monkeypatch.setattr("app.agent.genie.service.submit_order", forbidden)
    assert not any(e["type"] == "order" for e in collect("kar do"))
