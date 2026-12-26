from unittest.mock import MagicMock

import pytest

from app.commerce import service
from app.commerce.domain import Cart, CommerceError, Profile


def test_get_profile(monkeypatch):
    connection = MagicMock()
    connection.__enter__.return_value.execute.return_value.fetchone.return_value = {
        "city": "Mumbai", "diet": "veg", "allergens": ["peanut"],
    }
    monkeypatch.setattr(service, "connect", lambda: connection)
    assert service.get_profile("test-user") == Profile("Mumbai", "veg", ("peanut",))


def test_submit_requires_stored_preview(monkeypatch):
    db = MagicMock()
    connection = MagicMock()
    connection.__enter__.return_value = db
    monkeypatch.setattr(service, "connect", lambda: connection)
    monkeypatch.setattr(
        service, "load_cart",
        lambda *_: (Profile("Mumbai", "veg"), "cart-id", Cart()),
    )
    db.execute.return_value.fetchone.return_value = None
    with pytest.raises(CommerceError, match="valid preview"):
        service.submit_order("test-user", "missing", confirmed=True)
    assert db.execute.call_count == 1


def test_cancel_missing_order(monkeypatch):
    db = MagicMock()
    connection = MagicMock()
    connection.__enter__.return_value = db
    monkeypatch.setattr(service, "connect", lambda: connection)
    db.execute.return_value.fetchone.return_value = None
    with pytest.raises(CommerceError, match="Order not found"):
        service.cancel_order("test-user", "missing")
    assert db.execute.call_count == 1
