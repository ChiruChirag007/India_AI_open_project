export type CartLine = {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price_paise: number;
  subtotal_paise: number;
};
export type Cart = { items: CartLine[]; total_paise: number; version?: number; restaurant_id?: string | null };
export type Preview = Omit<Cart, "items"> & {
  items: (CartLine & { prep_minutes?: number })[];
  confirmation_id: string; expires_at: string;
  restaurant?: { id: string; name: string; cuisine: string; description: string };
  delivery_address?: string | null;
};
export type DishOption = {
  id: string; name: string; restaurant_id: string; restaurant_name: string;
  price_paise: number; prep_minutes: number; veg_type: string; rating?: number | null;
  allergens?: string[] | null; jain_friendly?: boolean; spice_level?: number | null;
  why_recommended?: string[];
};
export type SearchPage = { total: number; offset: number; next_offset: number | null; sort_by: "rating" | "price"; restaurant_id?: string | null };
export type Order = { id: string; status: string; total_paise: number };
export type OrderSummary = Order & { restaurant_name: string; created_at: string; restaurant_id: string };
export type OrderHistoryPage = { orders: OrderSummary[]; next_offset: number | null };
export type GroupOrder = {
  id: string;
  host: string;
  is_host: boolean;
  restaurant: { id: string; name: string } | null;
  status: "OPEN" | "PLACED" | "CANCELLED" | "EXPIRED";
  version: number;
  expires_at: string;
  members: { display_name: string; is_host: boolean }[];
  items: {
    dish_id: string; name: string; quantity: number; unit_price_paise: number;
    subtotal_paise: number; contributor: string; can_edit: boolean;
  }[];
  total_paise: number;
  placed_order_id: string | null;
};
export type ContextualSuggestions = {
  city: string;
  local_time: string;
  meal_period: string;
  weather: { temperature_c: number; precipitation_mm: number; condition: string } | null;
  weather_notice: string | null;
  attribution: string | null;
  dishes: DishOption[];
};
export type ChatEvent =
  | { type: "session"; session_id: string }
  | { type: "delta"; text: string }
  | { type: "interpretation"; english_text: string }
  | { type: "tool_start"; name: string; arguments: Record<string, unknown> }
  | { type: "tool_end"; name: string; result: unknown; status: string }
  | { type: "cart"; data: Cart }
  | { type: "preview"; data: Preview; language?: "english" | "hinglish" }
  | ({ type: "recommendations"; data: DishOption[]; browseable?: boolean;
      presentation?: "browse" | "recommend"; language?: "english" | "hinglish" } & SearchPage)
  | { type: "order"; data: Order }
  | { type: "order_selected"; data: Order }
  | { type: "order_history"; data: OrderHistoryPage }
  | { type: "error"; message: string; code?: string }
  | { type: "done" };

export type UserProfile = {
  display_name?: string | null;
  city: string;
  address?: string;
  diet: "veg" | "jain" | "eggetarian" | "nonveg";
  allergens: string[];
  budget: number;
};

export async function apiJson<T>(
  path: string, token?: string, options: RequestInit = {},
): Promise<T> {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export async function streamChat(
  token: string, sessionId: string, message: string,
  onEvent: (event: ChatEvent) => void, signal: AbortSignal, uiAction = false,
  replyLanguage?: "english" | "hinglish",
) {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({ message, session_id: sessionId, ui_action: uiAction, reply_language: replyLanguage }),
    signal,
  });
  if (!response.ok || !response.body) {
    throw new Error(`Chat request failed (${response.status}). Check your session and backend.`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finished = false;
  const consume = (frame: string) => {
    const data = frame.split("\n").filter(line => line.startsWith("data:"))
      .map(line => line.slice(5).trimStart()).join("\n");
    if (!data) return;
    const event = JSON.parse(data) as ChatEvent;
    if (event.type === "done" || event.type === "error") finished = true;
    onEvent(event);
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      buffer = buffer.replace(/\r\n/g, "\n");
      let boundary: number;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        consume(buffer.slice(0, boundary));
        buffer = buffer.slice(boundary + 2);
      }
      if (done) break;
    }
    if (buffer.trim()) consume(buffer);
    if (!finished) throw new Error("The chat stream ended early. Check your cart before retrying.");
  } finally {
    reader.releaseLock();
  }
}

export const rupees = (paise: number) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 })
    .format(paise / 100);
