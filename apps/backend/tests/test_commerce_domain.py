from datetime import datetime, timedelta, timezone

import pytest

from app.commerce.domain import (
    Cart, CommerceError, Dish, Profile, Restaurant, add_to_cart, can_cancel,
    check_dish, place_order, preview_order, search_restaurants, simulated_status,
    view_cart,
)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
RESTAURANT = Restaurant("R001", "Test", "Mumbai", "Indian", 4.5, True, 19.0, 72.8)
PROFILE = Profile("Mumbai", "veg", ("peanuts",))
DISH = Dish("D0001", "R001", "Dosa", "veg", True, (), 30000, 10)


def test_diet_and_allergen_rules():
    egg = Dish("D2", "R001", "Egg", "egg", False, (), 10000, 5)
    peanut = Dish("D3", "R001", "Chaat", "veg", False, ("peanut",), 10000, 5)
    unknown = Dish("D4", "R001", "Unknown", "veg", False, None, 10000, 5)
    for dish in (egg, peanut, unknown):
        with pytest.raises(CommerceError):
            check_dish(PROFILE, dish)
    check_dish(Profile("Mumbai", "eggetarian"), egg)
    with pytest.raises(CommerceError):
        check_dish(Profile("Mumbai", "jain"), peanut)


def test_cart_preview_and_order():
    cart = Cart()
    menu = {DISH.id: DISH}
    add_to_cart(cart, PROFILE, RESTAURANT, DISH, 2)
    assert view_cart(cart, menu)["total_paise"] == 60000
    preview, _ = preview_order(cart, menu, NOW)
    with pytest.raises(CommerceError):
        place_order(cart, PROFILE, RESTAURANT, menu, None, "", NOW, confirmed=True)
    with pytest.raises(CommerceError):
        place_order(cart, PROFILE, RESTAURANT, menu, preview, preview.confirmation_id, NOW)
    order = place_order(
        cart, PROFILE, RESTAURANT, menu, preview, preview.confirmation_id, NOW,
        confirmed=True,
    )
    assert order["status"] == "PLACED"
    assert not cart.items
    with pytest.raises(CommerceError):
        place_order(cart, PROFILE, RESTAURANT, menu, preview, preview.confirmation_id, NOW,
                    confirmed=True)


def test_changed_and_expired_previews():
    cart = Cart()
    menu = {DISH.id: DISH}
    add_to_cart(cart, PROFILE, RESTAURANT, DISH, 1)
    preview, _ = preview_order(cart, menu, NOW)
    with pytest.raises(CommerceError):
        place_order(cart, PROFILE, RESTAURANT, menu, preview, preview.confirmation_id,
                    NOW + timedelta(minutes=5), confirmed=True)
    add_to_cart(cart, PROFILE, RESTAURANT, DISH, 1)
    with pytest.raises(CommerceError):
        place_order(cart, PROFILE, RESTAURANT, menu, preview, preview.confirmation_id,
                    NOW, confirmed=True)


def test_high_total_needs_reconfirmation():
    cart = Cart()
    menu = {DISH.id: DISH}
    add_to_cart(cart, PROFILE, RESTAURANT, DISH, 7)
    preview, _ = preview_order(cart, menu, NOW)
    with pytest.raises(CommerceError, match="reconfirm"):
        place_order(cart, PROFILE, RESTAURANT, menu, preview, preview.confirmation_id,
                    NOW, confirmed=True)
    order = place_order(cart, PROFILE, RESTAURANT, menu, preview, preview.confirmation_id,
                        NOW, confirmed=True, high_total_reconfirmed=True)
    assert order["total_paise"] == 210000


def test_search_and_simulation():
    results = search_restaurants([RESTAURANT], [DISH], PROFILE, location=(19.0, 72.8))
    assert results[0]["eta_minutes"] == 11
    assert simulated_status(NOW, NOW + timedelta(seconds=90)) == "OUT_FOR_DELIVERY"
    assert not can_cancel("DELIVERED")
    assert can_cancel("PLACED")


def test_exact_2000_does_not_require_extra_confirmation():
    dish = Dish("D2000", "R001", "Meal", "veg", True, (), 200000, 10)
    cart = Cart()
    menu = {dish.id: dish}
    add_to_cart(cart, PROFILE, RESTAURANT, dish, 1)
    preview, _ = preview_order(cart, menu, NOW)
    order = place_order(cart, PROFILE, RESTAURANT, menu, preview, preview.confirmation_id,
                        NOW, confirmed=True)
    assert order["total_paise"] == 200000


def test_closed_restaurant_and_changed_diet_are_rejected():
    closed = Restaurant("R001", "Test", "Mumbai", "Indian", 4.5, False)
    with pytest.raises(CommerceError, match="closed"):
        add_to_cart(Cart(), PROFILE, closed, DISH, 1)
    cart = Cart()
    menu = {DISH.id: DISH}
    add_to_cart(cart, PROFILE, RESTAURANT, DISH, 1)
    preview, _ = preview_order(cart, menu, NOW)
    with pytest.raises(CommerceError, match="Jain"):
        place_order(cart, Profile("Mumbai", "jain"), RESTAURANT,
                    {DISH.id: Dish(DISH.id, "R001", "Dosa", "veg", False, (), 30000, 10)},
                    preview, preview.confirmation_id, NOW, confirmed=True)


def test_price_change_requires_new_preview():
    cart = Cart()
    add_to_cart(cart, PROFILE, RESTAURANT, DISH, 1)
    preview, _ = preview_order(cart, {DISH.id: DISH}, NOW)
    changed = Dish(DISH.id, "R001", "Dosa", "veg", True, (), 31000, 10)
    with pytest.raises(CommerceError, match="Price changed"):
        place_order(cart, PROFILE, RESTAURANT, {changed.id: changed}, preview,
                    preview.confirmation_id, NOW, confirmed=True)
