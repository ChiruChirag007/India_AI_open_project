"use client";

import { useEffect, useState } from "react";
import { apiJson, rupees, type Order, type OrderHistoryPage, type OrderSummary } from "../lib/api";

export default function OrderHistory({ token, selectedId, refreshKey, onSelect }: {
  token: string; selectedId?: string; refreshKey: number; onSelect: (order: Order) => void;
}) {
  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setOrders([]); setNext(null);
    apiJson<OrderHistoryPage>("/api/orders", token, { signal: controller.signal })
      .then(page => { setOrders(page.orders); setNext(page.next_offset); })
      .catch(() => { if (!controller.signal.aborted) setError("Could not load order history."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [token, refreshKey, reload]);

  async function loadMore() {
    if (next === null || loading) return;
    setLoading(true); setError("");
    try {
      const page = await apiJson<OrderHistoryPage>(`/api/orders?offset=${next}`, token);
      setOrders(previous => [...previous, ...page.orders]); setNext(page.next_offset);
    } catch { setError("Could not load more orders."); }
    finally { setLoading(false); }
  }
  return <section className="panel order-history" aria-label="Order history">
    <div className="preview-title">Order history</div>
    <p>Select an order to track or cancel it.</p>
    {loading && !orders.length && <small>Loading orders…</small>}
    {!loading && !error && !orders.length && <small>No placed orders yet.</small>}
    <div className="history-list">{orders.map(order => <button key={order.id}
      className={selectedId === order.id ? "selected" : ""} aria-pressed={selectedId === order.id}
      onClick={() => onSelect(order)}>
      <strong>{order.restaurant_name}</strong>
      <span>{order.status.replaceAll("_", " ")} · {rupees(order.total_paise)}</span>
      <small>{new Date(order.created_at).toLocaleString()} · {order.id.slice(0, 8)}</small>
    </button>)}</div>
    {error && <p role="alert">{error}</p>}
    <div className="tracking-actions">
      {next !== null && <button disabled={loading} onClick={loadMore}>Load more</button>}
      <button disabled={loading} onClick={() => setReload(n => n + 1)}>Refresh history</button>
    </div>
  </section>;
}
