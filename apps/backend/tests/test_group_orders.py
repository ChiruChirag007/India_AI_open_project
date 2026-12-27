from datetime import timedelta
from unittest.mock import MagicMock

import pytest

from app.commerce import group_orders
from app.commerce.domain import CommerceError, Dish, Profile, Restaurant


def test_non_member_cannot_read_group():
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = None

    with pytest.raises(CommerceError, match="not a member"):
        group_orders._require_member(
            db, "00000000-0000-0000-0000-000000000001", "user-id",
        )


@pytest.mark.parametrize("operation", [
    group_orders.create_group_preview,
    group_orders.place_group_order,
])
def test_only_host_can_preview_or_place_group_order(monkeypatch, operation):
    group_id = "00000000-0000-0000-0000-000000000001"
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = {
        "id": group_id,
        "host_user_id": "host-id",
        "status": "OPEN",
        "expires_at": group_orders.now() + timedelta(minutes=10),
    }
    connection = MagicMock()
    connection.__enter__.return_value = db
    monkeypatch.setattr(group_orders, "connect", lambda: connection)

    with pytest.raises(CommerceError, match="Only the group host"):
        if operation is group_orders.place_group_order:
            operation("other-user", group_id, "00000000-0000-0000-0000-000000000002")
        else:
            operation("other-user", group_id)
    assert db.execute.call_count == 1


def test_group_preview_rechecks_each_contributors_allergens(monkeypatch):
    rows = [{
        "dish_id": "D1",
        "user_id": "contributor",
        "quantity": 1,
        "diet": "veg",
        "allergens": ["peanut"],
        "name": "Peanut Curry",
        "price_paise": 10000,
        "restaurant_id": "R1",
    }]

    class FakeDB:
        def execute(self, *_args, **_kwargs):
            cursor = MagicMock()
            cursor.fetchall.return_value = rows
            return cursor

    monkeypatch.setattr(
        group_orders, "load_restaurant",
        lambda *_args: Restaurant("R1", "Local", "Pune", "Indian", 4.5, True),
    )
    dish = Dish("D1", "R1", "Peanut Curry", "veg", True, ("peanut",), 10000, 10)

    with pytest.raises(CommerceError, match="excluded allergen"):
        group_orders._validate_contributions(
            FakeDB(), {"id": "00000000-0000-0000-0000-000000000001",
                       "restaurant_id": "R1"},
            {"D1": dish}, Profile("Pune", "veg"),
        )


def test_group_preview_rejects_closed_or_wrong_city_restaurant(monkeypatch):
    rows = [{
        "dish_id": "D1",
        "user_id": "contributor",
        "quantity": 1,
        "diet": "veg",
        "allergens": [],
        "name": "Dosa",
        "price_paise": 10000,
        "restaurant_id": "R1",
    }]

    class FakeDB:
        def execute(self, *_args, **_kwargs):
            cursor = MagicMock()
            cursor.fetchall.return_value = rows
            return cursor

    monkeypatch.setattr(
        group_orders, "load_restaurant",
        lambda *_args: Restaurant("R1", "Local", "Delhi", "Indian", 4.5, False),
    )
    dish = Dish("D1", "R1", "Dosa", "veg", True, (), 10000, 10)

    with pytest.raises(CommerceError, match="closed or outside"):
        group_orders._validate_contributions(
            FakeDB(), {"id": "00000000-0000-0000-0000-000000000001",
                       "restaurant_id": "R1"},
            {"D1": dish}, Profile("Pune", "veg"),
        )


def test_group_preview_rejects_a_dish_from_another_restaurant(monkeypatch):
    class FakeDB:
        def execute(self, *_args, **_kwargs):
            cursor = MagicMock()
            cursor.fetchall.return_value = [{
                "dish_id": "D1", "user_id": "contributor", "quantity": 1,
                "diet": "veg", "allergens": [], "name": "Dosa",
                "price_paise": 10000, "restaurant_id": "R2",
            }]
            return cursor

    monkeypatch.setattr(
        group_orders, "load_restaurant",
        lambda *_args: Restaurant("R1", "Local", "Pune", "Indian", 4.5, True),
    )
    dish = Dish("D1", "R2", "Dosa", "veg", True, (), 10000, 10)

    with pytest.raises(CommerceError, match="different restaurant"):
        group_orders._validate_contributions(
            FakeDB(), {"id": "00000000-0000-0000-0000-000000000001",
                       "restaurant_id": "R1"},
            {"D1": dish}, Profile("Pune", "veg"),
        )
