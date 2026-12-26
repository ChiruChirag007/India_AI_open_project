from unittest.mock import MagicMock

from app.simulator import worker


def test_worker_advances_pending_orders(monkeypatch):
    connection = MagicMock()
    connection.__enter__.return_value.execute.return_value.fetchall.return_value = [
        {"id": "order-1", "user_id": "user-1"},
        {"id": "order-2", "user_id": "user-2"},
    ]
    calls = []
    monkeypatch.setattr(worker.service, "connect", lambda: connection)
    monkeypatch.setattr(worker.service, "track_order", lambda user, order: calls.append((user, order)))
    assert worker.advance_pending_orders() == 2
    assert calls == [("user-1", "order-1"), ("user-2", "order-2")]
