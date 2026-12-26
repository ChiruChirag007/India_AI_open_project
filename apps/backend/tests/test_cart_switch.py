from unittest.mock import MagicMock

import pytest

from app.commerce import service
from app.commerce.domain import Cart, CommerceError, Dish, Profile, Restaurant


def test_switch_rejects_changed_cart_before_deleting(monkeypatch):
    db = MagicMock()
    connection = MagicMock()
    connection.__enter__.return_value = db
    monkeypatch.setattr(service, "connect", lambda: connection)
    monkeypatch.setattr(service, "load_cart", lambda *_: (Profile("Mumbai", "veg"), "cart", Cart(version=4)))
    with pytest.raises(CommerceError, match="cart changed"):
        service.replace_cart_item("user", "D0001", 3)
    db.execute.assert_not_called()


def test_switch_validates_allergens_before_deleting(monkeypatch):
    db = MagicMock()
    connection = MagicMock()
    connection.__enter__.return_value = db
    dish = Dish("D0001", "R002", "Rice", "veg", True, ("peanut",), 10000, 10)
    monkeypatch.setattr(service, "connect", lambda: connection)
    monkeypatch.setattr(service, "load_cart", lambda *_: (Profile("Mumbai", "veg", ("peanut",)), "cart", Cart(version=4)))
    monkeypatch.setattr(service, "load_menu", lambda *_: {dish.id: dish})
    with pytest.raises(CommerceError, match="allergen"):
        service.replace_cart_item("user", dish.id, 4)
    db.execute.assert_not_called()


def test_switch_replaces_cart_after_validation(monkeypatch):
    db = MagicMock()
    connection = MagicMock()
    connection.__enter__.return_value = db
    dish = Dish("D0001", "R002", "Rice", "veg", True, (), 10000, 10)
    restaurant = Restaurant("R002", "Kitchen", "Mumbai", "Indian", 4, True)
    saved = []
    monkeypatch.setattr(service, "connect", lambda: connection)
    monkeypatch.setattr(service, "load_cart", lambda *_: (Profile("Mumbai", "veg"), "cart", Cart("R001", {"D0002": 1}, 4)))
    monkeypatch.setattr(service, "load_menu", lambda *_: {dish.id: dish})
    monkeypatch.setattr(service, "load_restaurant", lambda *_: restaurant)
    monkeypatch.setattr(service, "save_cart", lambda db, cart_id, cart: saved.append(cart))
    result = service.replace_cart_item("user", dish.id, 4)
    assert result["restaurant_id"] == "R002" and result["version"] == 5
    assert [line["dish_id"] for line in result["items"]] == ["D0001"]
    assert saved[0].items == {"D0001": 1}
    assert db.execute.call_count == 2
