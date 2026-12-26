"use client";

import { useEffect, useState } from "react";
import { apiJson, rupees, type Order } from "../lib/api";

const stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const labels: Record<string, string> = {
  PLACED: "Placed", ACCEPTED: "Accepted", PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "Out for delivery", DELIVERED: "Delivered", CANCELLED: "Cancelled",
};

export default function OrderTracker({ order, token, onCancelled }: {
  order: Order; token: string; onCancelled: () => void;
}) {
  const [status, setStatus] = useState(order.status);
  const [connection, setConnection] = useState("Connecting");
  const [cancelPrompt, setCancelPrompt] = useState(false);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = 2000;
    const connect = async () => {
      try {
        const response = await fetch(`/api/orders/${encodeURIComponent(order.id)}/events`, {
          headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
          signal: controller.signal, cache: "no-store",
        });
        if ([401, 403, 404].includes(response.status)) {
          setConnection("Tracking unavailable. Sign in again or check the order ID.");
          return;
        }
        if (!response.ok || !response.body) throw new Error("Tracking unavailable");
        setConnection("Live"); delay = 2000;
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        try {
          while (!controller.signal.aborted) {
            const { value, done } = await reader.read();
            buffer += decoder.decode(value, { stream: !done });
            buffer = buffer.replace(/\r\n/g, "\n");
            let boundary: number;
            while ((boundary = buffer.indexOf("\n\n")) !== -1) {
              const frame = buffer.slice(0, boundary);
              buffer = buffer.slice(boundary + 2);
              const data = frame.split("\n").find(line => line.startsWith("data:"));
              if (!data || frame.includes("event: unavailable")) continue;
              const update = JSON.parse(data.slice(5).trim()) as { order_id: string; status: string };
              if (update.order_id !== order.id || !(update.status in labels)) continue;
              setStatus(previous => ["DELIVERED", "CANCELLED"].includes(previous) ? previous : update.status);
              if (["DELIVERED", "CANCELLED"].includes(update.status)) {
                setConnection("Tracking complete");
                await reader.cancel();
                return;
              }
            }
            if (done) break;
          }
        } finally { reader.releaseLock(); }
      } catch {
        if (controller.signal.aborted) return;
      }
      if (!controller.signal.aborted) {
        setConnection("Reconnecting…");
        timer = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 15000);
      }
    };
    void connect();
    return () => { controller.abort(); if (timer) clearTimeout(timer); };
  }, [order.id, token]);

  async function cancelOrder() {
    setCancelBusy(true); setError("");
    try {
      await apiJson(`/api/orders/${encodeURIComponent(order.id)}/cancel`, token, { method: "POST" });
      setStatus("CANCELLED"); setCancelPrompt(false);
      onCancelled();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not cancel order."); }
    finally { setCancelBusy(false); }
  }

  return <section className="panel order-receipt" aria-label="Live order tracking">
    <div className="preview-title">Order tracking</div>
    <div className="preview-total"><span>{labels[status] || status}</span><strong>{rupees(order.total_paise)}</strong></div>
    <small>Order ID</small><code>{order.id}</code>
    <ol className="tracking-stages">
      {stages.map((stage, index) => <li key={stage}
        aria-current={status === stage ? "step" : undefined}
        className={status !== "CANCELLED" && stages.indexOf(status) >= index ? "reached" : ""}>
        {labels[stage]}</li>)}
    </ol>
    <small role="status">{connection}</small>
    {["PLACED", "ACCEPTED"].includes(status) && (cancelPrompt
      ? <div className="tracking-actions"><button disabled={cancelBusy} onClick={cancelOrder}>Confirm cancellation</button>
          <button disabled={cancelBusy} onClick={() => setCancelPrompt(false)}>Keep order</button></div>
      : <button className="cancel-checkout" onClick={() => setCancelPrompt(true)}>Cancel order</button>)}
    {error && <p role="alert">{error}</p>}
  </section>;
}
