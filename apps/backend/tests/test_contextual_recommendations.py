from io import BytesIO

import pytest

from app.api import recommendations
from app.commerce.contextual import contextual_dishes, meal_period
from app.commerce.domain import Dish, Profile, Restaurant
from app.weather import WeatherUnavailable, current_city_weather


def test_contextual_suggestions_apply_city_budget_diet_and_weather():
    restaurants = [
        Restaurant("R1", "Local", "Pune", "Indian", 4.5, True),
        Restaurant("R2", "Closed", "Pune", "Indian", 5.0, False),
        Restaurant("R3", "Other city", "Delhi", "Indian", 5.0, True),
    ]
    dishes = [
        Dish("D1", "R1", "Tomato Soup", "veg", True, (), 25000, 10, rating=4.0),
        Dish("D2", "R1", "Chicken Biryani", "nonveg", False, (), 20000, 10, rating=5.0),
        Dish("D3", "R1", "Peanut Chaat", "veg", True, ("peanut",), 10000, 5),
        Dish("D4", "R1", "Lassi", "veg", True, (), 45000, 5),
        Dish("D5", "R2", "Rainy Day Soup", "veg", True, (), 10000, 5),
        Dish("D6", "R3", "Rainy Day Soup", "veg", True, (), 10000, 5),
    ]

    suggestions = contextual_dishes(
        restaurants, dishes, Profile("Pune", "veg", ("peanut",)), "dinner",
        {"condition": "rainy"}, budget_paise=40000,
    )

    assert [dish["id"] for dish in suggestions] == ["D1"]
    assert "weather-aware" in suggestions[0]["why_recommended"][0]


def test_meal_period_boundaries():
    assert meal_period(4) == "late night"
    assert meal_period(5) == "breakfast"
    assert meal_period(11) == "lunch"
    assert meal_period(16) == "evening"
    assert meal_period(19) == "dinner"
    assert meal_period(23) == "late night"


def test_weather_uses_city_coordinates_and_validates_response(monkeypatch):
    payload = b'{"current":{"temperature_2m":34,"precipitation":0,"weather_code":0}}'

    def fake_urlopen(request, timeout):
        assert "latitude=19.076" in request.full_url
        assert "longitude=72.8777" in request.full_url
        assert timeout == 4
        return BytesIO(payload)

    monkeypatch.setattr("app.weather.urlopen", fake_urlopen)
    assert current_city_weather("Mumbai") == {
        "temperature_c": 34.0, "precipitation_mm": 0.0, "condition": "hot",
    }

    monkeypatch.setattr(
        "app.weather.urlopen",
        lambda *_args, **_kwargs: BytesIO(b'{"current":{"temperature_2m":"hot"}}'),
    )
    with pytest.raises(WeatherUnavailable, match="incomplete"):
        current_city_weather("Mumbai")


def test_contextual_endpoint_falls_back_when_weather_is_unavailable(monkeypatch):
    profile = Profile("Pune", "veg")
    connection = MagicConnection({"default_budget_paise": 40000})
    monkeypatch.setattr(recommendations.service, "get_profile", lambda _user: profile)
    monkeypatch.setattr(recommendations.service, "connect", lambda: connection)
    def unavailable_weather(_city):
        raise WeatherUnavailable("offline")

    monkeypatch.setattr(recommendations, "current_city_weather", unavailable_weather)
    monkeypatch.setattr(recommendations, "load_city_catalog", lambda _city: ([], []))
    monkeypatch.setattr(recommendations, "contextual_dishes", lambda *_args, **_kwargs: [])

    result = recommendations.contextual("user-id")

    assert result["weather"] is None
    assert result["attribution"] is None
    assert "Weather is unavailable" in result["weather_notice"]
    assert result["dishes"] == []


class MagicConnection:
    def __init__(self, budget_row):
        self.budget_row = budget_row

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, *_args, **_kwargs):
        return MagicCursor(self.budget_row)


class MagicCursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row
