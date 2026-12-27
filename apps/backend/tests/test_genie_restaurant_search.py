import asyncio

from app.agent.genie import (
    ChatSession, _run_genie, make_tools, nonveg_restaurant_listing_request,
)
from app.commerce.catalog import search_restaurants_serving_nonveg
from app.commerce.domain import Dish, Profile, Restaurant


def test_nonveg_restaurant_listing_only_matches_restaurant_discovery():
    assert nonveg_restaurant_listing_request(
        "can you give restaurants list who deliver non-veg dishes"
    )
    assert nonveg_restaurant_listing_request(
        "show restaurants that serve non vegetarian food"
    )
    assert not nonveg_restaurant_listing_request(
        "add non-veg chicken to my cart"
    )


def test_veg_profile_can_discover_nonveg_restaurants_without_bypassing_allergens():
    restaurants = [
        Restaurant("R1", "Safe Kitchen", "Bengaluru", "Indian", 4.5, True),
        Restaurant("R2", "Peanut House", "Bengaluru", "Indian", 4.8, True),
        Restaurant("R3", "Closed Grill", "Bengaluru", "Indian", 4.2, False),
        Restaurant("R4", "Other City", "Mumbai", "Indian", 4.9, True),
    ]
    dishes = [
        Dish("D1", "R1", "Chicken Curry", "nonveg", False, (), 25000, 15),
        Dish("D2", "R2", "Peanut Chicken", "nonveg", False, ("peanut",), 18000, 15),
        Dish("D3", "R3", "Grilled Chicken", "nonveg", False, (), 20000, 15),
        Dish("D4", "R4", "Chicken Rice", "nonveg", False, (), 22000, 15),
        Dish("D5", "R1", "Paneer", "veg", True, (), 15000, 10),
    ]

    result = search_restaurants_serving_nonveg(
        Profile("Bengaluru", "veg", ("peanut",)),
        catalog_data=(restaurants, dishes),
    )

    assert [item["name"] for item in result["restaurants"]] == ["Safe Kitchen"]
    assert result["restaurants"][0]["min_price_paise"] == 25000


def test_restaurant_tool_accepts_nonveg_listing_filter_for_veg_profile(monkeypatch):
    restaurants = [Restaurant("R1", "Chicken Kitchen", "Bengaluru", "Indian", 4.5, True)]
    dishes = [Dish("D1", "R1", "Chicken Curry", "nonveg", False, (), 25000, 15)]
    monkeypatch.setattr(
        "app.agent.genie.service.get_profile",
        lambda *_args: Profile("Bengaluru", "veg"),
    )
    monkeypatch.setattr(
        "app.agent.genie.load_city_catalog", lambda _city: (restaurants, dishes),
    )
    tools = {tool.name: tool for tool in make_tools("user", ChatSession())}

    result = tools["search_restaurants"].invoke({"serves_dish_type": "nonveg"})

    assert [item["name"] for item in result["restaurants"]] == ["Chicken Kitchen"]


def test_explicit_nonveg_restaurant_query_does_not_change_profile_diet(monkeypatch):
    session = ChatSession()
    restaurants = [Restaurant("R1", "Chicken Kitchen", "Bengaluru", "Indian", 4.5, True)]
    dishes = [Dish("D1", "R1", "Chicken Curry", "nonveg", False, (), 25000, 15)]
    monkeypatch.setattr("app.agent.genie.get_session", lambda *_args: session)
    monkeypatch.setattr(
        "app.agent.genie.service.get_profile",
        lambda *_args: Profile("Bengaluru", "veg"),
    )
    monkeypatch.setattr(
        "app.agent.genie.load_city_catalog", lambda _city: (restaurants, dishes),
    )

    def unexpected_interpretation(_text):
        raise AssertionError("This explicit restaurant listing should be deterministic.")

    monkeypatch.setattr(
        "app.agent.genie.interpretation.interpret", unexpected_interpretation,
    )

    async def collect():
        return [
            event async for event in _run_genie(
                "user", "session", "can you give restaurants list who deliver non-veg dishes",
            )
        ]

    events = asyncio.run(collect())
    reply = next(event["text"] for event in events if event["type"] == "delta")
    tool_result = next(
        event["result"] for event in events
        if event["type"] == "tool_end" and event["name"] == "search_restaurants"
    )

    assert "Chicken Kitchen" in reply
    assert "diet still applies" in reply
    assert tool_result["restaurants"][0]["name"] == "Chicken Kitchen"
    assert session.required_diets == set()
