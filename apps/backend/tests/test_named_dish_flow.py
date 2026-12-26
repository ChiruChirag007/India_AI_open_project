import asyncio

from app.agent.genie import ChatSession, _run_genie, named_add_request, normalized_dish_name, resolve_named_dish
from app.commerce.domain import Dish, Profile, Restaurant


def collect(text):
    async def run():
        return [e async for e in _run_genie("user", "session", text)]
    return asyncio.run(run())


def test_name_normalization_and_request():
    assert named_add_request("Chettinad Chicken (Special) Roll add karo") == "Chettinad Chicken (Special) Roll"
    assert normalized_dish_name("Chettinad Chicken (Special)") == "chettinad chicken special"
    assert named_add_request("Add dish D0001 to my cart") is None


def test_fuzzy_match_is_never_added_and_yes_previews_after_add(monkeypatch):
    session = ChatSession(hinglish=True)
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.resolve_named_dish", lambda *a: (
        [], [{"id": "D0014", "name": "Chettinad Chicken (Special)"}]))
    def forbidden(*a, **kw):
        raise AssertionError("Similar dishes must not be added automatically")
    monkeypatch.setattr("app.agent.genie.service.add_item", forbidden)
    events = collect("Chettinad Chicken (Special) Roll add karo")
    assert any(e["type"] == "recommendations" for e in events)
    session.awaiting_preview = True
    monkeypatch.setattr("app.agent.genie.service.create_preview", lambda *a, **kw: {
        "confirmation_id": "token", "total_paise": 10000, "items": [],
    })
    monkeypatch.setattr("app.agent.genie.service.submit_order", forbidden)
    assert any(e["type"] == "preview" for e in collect("haan"))
    assert not session.awaiting_preview


def test_similar_names_respect_profile_and_do_not_become_exact(monkeypatch):
    restaurant = Restaurant("R001", "Kitchen", "Mumbai", "Indian", 4.5, True)
    safe = Dish("D0001", "R001", "Chettinad Chicken (Special)", "nonveg", False, (), 20000, 15)
    unsafe = Dish("D0002", "R001", "Chettinad Chicken (Special)", "nonveg", False, ("peanut",), 20000, 15)
    monkeypatch.setattr("app.agent.genie.service.get_profile", lambda _: Profile("Mumbai", "nonveg", ("peanut",)))
    monkeypatch.setattr("app.agent.genie.load_city_catalog", lambda _: ([restaurant], [safe, unsafe]))
    exact, similar = resolve_named_dish("user", ChatSession(), "Chettinad Chicken (Special) Roll")
    assert not exact
    assert [d["id"] for d in similar] == ["D0001"]
