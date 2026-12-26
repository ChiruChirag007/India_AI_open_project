import asyncio

from app.agent.genie import (
    ChatSession, _run_genie, declines_checkout, search_options, simple_food_search,
)
from app.commerce.domain import Dish, Profile, Restaurant


def test_simple_food_search_preserves_nonveg_and_budget():
    assert simple_food_search("Find non-vegetarian food under ₹500") == ("nonveg", 500)
    assert simple_food_search("Find Jain food under ₹300") == ("jain", 300)
    assert simple_food_search("Find spicy non-vegetarian food under ₹500") is None


def test_search_options_respects_profile_and_offers_multiple_dishes(monkeypatch):
    restaurants = [Restaurant("R001", "Kitchen", "Bengaluru", "Indian", 4, True)]
    dishes = [
        Dish("D0001", "R001", "Chicken", "nonveg", False, (), 10000, 12),
        Dish("D0002", "R001", "Fish", "nonveg", False, ("peanut",), 12000, 15),
        Dish("D0003", "R001", "Mutton", "nonveg", False, (), 20000, 20),
        Dish("D0004", "R001", "Expensive", "nonveg", False, (), 60000, 20),
        Dish("D0005", "R001", "Rice", "veg", True, (), 9000, 10),
    ]
    monkeypatch.setattr("app.agent.genie.service.get_profile", lambda _: Profile("Bengaluru", "nonveg", ("peanut",)))
    monkeypatch.setattr("app.agent.genie.load_city_catalog", lambda _: (restaurants, dishes))
    options = search_options("user", ChatSession(), "nonveg", 500)["dishes"]
    assert {d["id"] for d in options} == {"D0001", "D0003"}


def test_search_pages_rank_all_matches_and_can_sort_by_price(monkeypatch):
    restaurants = [Restaurant("R001", "Kitchen", "Bengaluru", "Indian", 4, True)]
    dishes = [Dish(f"D{i:04}", "R001", f"Dish {i}", "nonveg", False, (),
                   i * 1000, 10, rating=i / 2) for i in range(1, 11)]
    monkeypatch.setattr("app.agent.genie.service.get_profile", lambda _: Profile("Bengaluru", "nonveg"))
    monkeypatch.setattr("app.agent.genie.load_city_catalog", lambda _: (restaurants, dishes))
    session = ChatSession()
    first = search_options("user", session, "nonveg", 100, sort_by="rating")
    second = search_options("user", session, "nonveg", 100, offset=first["next_offset"], sort_by="rating")
    cheapest = search_options("user", session, "nonveg", 100, sort_by="price")
    assert first["total"] == 10 and first["next_offset"] == 8
    assert first["dishes"][0]["id"] == "D0010"
    assert {d["id"] for d in first["dishes"] + second["dishes"]} == {d.id for d in dishes}
    assert second["next_offset"] is None
    assert cheapest["dishes"][0]["id"] == "D0001"


def test_decline_clears_preview_without_placing_order(monkeypatch):
    session = ChatSession(pending_preview={"confirmation_id": "test", "total_paise": 9200})
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_: session)
    monkeypatch.setattr("app.agent.genie.service.get_cart", lambda _: {"items": [{"dish_id": "D0001"}], "total_paise": 9200})
    def unexpected_order(*args, **kwargs):
        raise AssertionError("Declining must never submit an order")
    monkeypatch.setattr("app.agent.genie.service.submit_order", unexpected_order)
    async def collect():
        return [event async for event in _run_genie("user", "session", "don't order..")]
    events = asyncio.run(collect())
    assert declines_checkout("don't order..")
    assert session.pending_preview is None
    assert next(e for e in events if e["type"] == "cart")["data"]["total_paise"] == 9200
    assert not any(e["type"] == "order" for e in events)
