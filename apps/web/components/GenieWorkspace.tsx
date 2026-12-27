"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Icon, PlateArtwork } from "./Artwork";
import VoiceInput from "./VoiceInput";
import OrderTracker from "./OrderTracker";
import OrderHistory from "./OrderHistory";
import GroupOrderPanel from "./GroupOrderPanel";
import {
  apiJson, streamChat, rupees, type Cart, type ChatEvent, type UserProfile, type Preview, type Order,
  type DishOption, type SearchPage, type GroupOrder, type ContextualSuggestions,
} from "../lib/api";

type Message = { id: string; role: "user" | "genie"; text: string; translation?: string; options?: DishOption[];
  search?: SearchPage; presentation?: "browse" | "recommend"; language?: "english" | "hinglish";
  weatherAttribution?: boolean };
type Trace = { id: string; name: string; args?: unknown; result?: unknown; status: "running" | "done" | "error" };
type CardAction = { kind: "browse" | "add" | "replace"; messageId: string; dishId?: string };
type CardFeedback = { messageId: string; dishId?: string; text: string; conflict?: boolean; success?: boolean };
type SidebarTab = "cart" | "orders" | "activity" | "group";
const checkoutPhrase = (text: string) => text.trim().toLowerCase().replace(/[.!?।]+$/u, "").trim().replace(/\s+/g, " ");
const affirmativePhrases = new Set([
  "yes", "confirm order", "haan", "ha", "haan kar do", "ha kar do", "kar do",
  "order kar do", "order confirm kar do", "confirm kar do", "हाँ", "हां", "कर दो",
  "हाँ कर दो", "हां कर दो", "ऑर्डर कर दो",
]);
const highTotalPhrases = new Set([
  "confirm high total", "high total confirm kar do", "high total reconfirm kar do",
  "बड़ी राशि की पुष्टि करता हूँ",
]);

const suggestions = [
  "Find spicy vegetarian food under ₹300",
  "Show me my cart",
  "Find Jain friendly restaurants",
];
const cities = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const diets: UserProfile["diet"][] = ["veg", "jain", "eggetarian", "nonveg"];

function FormattedMessage({ text }: { text: string }) {
  const lines = text.split("\n");
  const blocks = [];
  const cells = (line: string) => {
    const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
    return trimmed.includes("|") ? trimmed.split("|").map(cell => cell.trim()) : null;
  };
  const inline = (value: string, keyPrefix: string) => value.split(/(\*\*[^*]+\*\*)/g).map((part, index) =>
    part.startsWith("**") && part.endsWith("**")
      ? <strong key={`${keyPrefix}-${index}`}>{part.slice(2, -2)}</strong> : part);

  for (let index = 0; index < lines.length;) {
    const headers = cells(lines[index]);
    const separator = index + 1 < lines.length ? cells(lines[index + 1]) : null;
    if (headers && separator && headers.length > 1 && separator.length === headers.length &&
        separator.every(cell => /^:?-{3,}:?$/.test(cell))) {
      const rows: string[][] = [];
      let end = index + 2;
      while (end < lines.length) {
        const row = cells(lines[end]);
        if (!row || !lines[end].trim()) break;
        rows.push(row);
        end += 1;
      }
      blocks.push(<div className="menu-table-scroll" key={`table-${index}`}>
        <table className="menu-table">
          <thead><tr>{headers.map((header, cellIndex) =>
            <th key={`header-${cellIndex}`}>{inline(header, `header-${cellIndex}`)}</th>)}</tr></thead>
          <tbody>{rows.map((row, rowIndex) => <tr key={`row-${rowIndex}`}>
            {headers.map((_, cellIndex) =>
              <td key={`cell-${cellIndex}`}>{inline(row[cellIndex] || "", `row-${rowIndex}-${cellIndex}`)}</td>)}
          </tr>)}</tbody>
        </table>
      </div>);
      index = end;
      continue;
    }

    const line = lines[index];
    const bullet = /^\s*[-*•]\s+/.test(line);
    const content = bullet ? line.replace(/^\s*[-*•]\s+/, "") : line;
    blocks.push(<div className={bullet ? "message-bullet" : undefined} key={`line-${index}`}>
      {bullet && <span aria-hidden="true">•</span>}
      <span>{inline(content, `line-${index}`)}</span>
    </div>);
    index += 1;
  }
  return <div className="formatted-message">{blocks}</div>;
}

export default function GenieWorkspace() {
  const [token, setToken] = useState("");
  const [accountMode, setAccountMode] = useState(false);
  const [profileReady, setProfileReady] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [authAction, setAuthAction] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [signupName, setSignupName] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [authError, setAuthError] = useState("");
  const [profile, setProfile] = useState<UserProfile>({
    city: "Bengaluru", diet: "veg", allergens: [], budget: 500,
  });
  const [profileDraft, setProfileDraft] = useState<UserProfile>(profile);
  const [profileOpen, setProfileOpen] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [profileError, setProfileError] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [chatRestored, setChatRestored] = useState(false);
  const [draft, setDraft] = useState("");
  const [replyLanguage, setReplyLanguage] = useState<"auto" | "english" | "hinglish">("auto");
  const [busy, setBusy] = useState(false);
  const [cart, setCart] = useState<Cart>({ items: [], total_paise: 0 });
  const [groupOrder, setGroupOrder] = useState<GroupOrder | null>(null);
  const [contextLoading, setContextLoading] = useState(false);
  const [lastOrder, setLastOrder] = useState<Order | null>(null);
  const [historyVersion, setHistoryVersion] = useState(0);
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>("cart");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewHinglish, setPreviewHinglish] = useState(false);
  const [highStage, setHighStage] = useState(false);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [notice, setNotice] = useState("");
  const [cardFeedback, setCardFeedback] = useState<CardFeedback | null>(null);
  const skipScroll = useRef(false);
  const sessionId = useRef("");
  const chatEnd = useRef<HTMLDivElement>(null);
  const sidebarContent = useRef<HTMLDivElement>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    if (sessionStorage.getItem("twiggy_demo_token") &&
        sessionStorage.getItem("twiggy_account_mode") === "true") {
      try {
        const saved = JSON.parse(sessionStorage.getItem("twiggy_chat_history") || "null");
        if (saved && typeof saved.sessionId === "string" && Array.isArray(saved.messages)) {
          sessionId.current = saved.sessionId;
          setMessages(saved.messages.filter((m: Message) =>
            m && typeof m.id === "string" && typeof m.text === "string" &&
            (m.role === "user" || m.role === "genie")).slice(-100));
        }
      } catch { /* Ignore an incomplete browser session. */ }
    }
    setChatRestored(true);
  }, []);

  useEffect(() => {
    if (!chatRestored || !token || busy || !sessionId.current) return;
    try {
      sessionStorage.setItem("twiggy_chat_history", JSON.stringify({
        sessionId: sessionId.current, messages: messages.slice(-100),
      }));
    } catch { /* Storage may be unavailable or full. */ }
  }, [chatRestored, token, busy, messages]);

  useEffect(() => {
    sidebarContent.current?.scrollTo({ top: 0 });
  }, [sidebarTab]);

  useEffect(() => {
    if (!token) return;
    const orderId = sessionStorage.getItem("twiggy_last_order");
    if (!orderId) return;
    const controller = new AbortController();
    apiJson<Order>(`/api/orders/${encodeURIComponent(orderId)}`, token, { signal: controller.signal })
      .then(order => setLastOrder(order))
      .catch(() => { /* Keep the ID for a later retry if the connection fails. */ });
    return () => controller.abort();
  }, [token]);

  useEffect(() => {
    const saved = sessionStorage.getItem("twiggy_demo_token");
    if (saved) {
      const isAccount = sessionStorage.getItem("twiggy_account_mode") === "true";
      if (!isAccount) {
        sessionStorage.removeItem("twiggy_demo_token");
        sessionStorage.removeItem("twiggy_demo_profile");
        sessionStorage.removeItem("twiggy_account_mode");
        sessionStorage.removeItem("twiggy_last_order");
        sessionStorage.removeItem("twiggy_chat_history");
        setMessages([]);
        sessionId.current = "";
        return;
      }
      setToken(saved);
      setAccountMode(true);
      apiJson<UserProfile>("/api/account/profile", saved).then(async p => {
        setProfile(p); setProfileReady(true);
        if (!p.display_name) { setProfileDraft(p); setProfileOpen(true); }
        setCart(await apiJson<Cart>("/api/cart", saved));
      }).catch(error => {
        if (error instanceof Error && error.message === "Profile not created") {
          setProfileDraft({ city: "Bengaluru", diet: "veg", allergens: [], budget: 500, address: "" });
          setProfileOpen(true);
        } else {
          setNotice("Your session may have expired. Sign in again.");
          setToken(""); setAccountMode(false);
          setMessages([]); sessionId.current = "";
          sessionStorage.removeItem("twiggy_demo_token");
          sessionStorage.removeItem("twiggy_demo_profile");
          sessionStorage.removeItem("twiggy_account_mode");
          sessionStorage.removeItem("twiggy_chat_history");
        }
      });
    }
    return () => request.current?.abort();
  }, []);

  useEffect(() => {
    if (!skipScroll.current) chatEnd.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [messages, busy]);

  async function connectProfile(event: FormEvent) {
    event.preventDefault();
    setConnecting(true);
    setProfileError("");
    try {
      const saved = await apiJson<UserProfile>("/api/account/profile", token, {
        method: "PUT", body: JSON.stringify(profileDraft),
      });
      const nextCart = await apiJson<Cart>("/api/cart", token);
      setProfile(saved); setProfileReady(true); setCart(nextCart);
      sessionStorage.setItem("twiggy_demo_profile", JSON.stringify(saved));
      setProfileOpen(false); setPreview(null); setHighStage(false);
      setNotice("Profile saved.");
    } catch (error) {
      setProfileError(error instanceof Error ? error.message : "Could not save your profile.");
    } finally {
      setConnecting(false);
    }
  }

  async function authenticate(event: FormEvent) {
    event.preventDefault(); setConnecting(true); setAuthError("");
    try {
      const result = await apiJson<{ token: string | null; check_email?: boolean; display_name?: string | null }>(
        `/api/account/${authAction}`, undefined,
        { method: "POST", body: JSON.stringify({ email, password,
          ...(authAction === "signup" ? { display_name: signupName } : {}) }) },
      );
      if (!result.token) {
        setAuthError("Check your email for the confirmation link, then log in.");
        setAuthAction("login"); setPassword(""); return;
      }
      let saved: UserProfile | null = null;
      try { saved = await apiJson<UserProfile>("/api/account/profile", result.token); }
      catch (error) {
        if (!(error instanceof Error) || error.message !== "Profile not created") throw error;
      }
      const nextCart = saved ? await apiJson<Cart>("/api/cart", result.token) : { items: [], total_paise: 0 };
      sessionStorage.setItem("twiggy_demo_token", result.token);
      sessionStorage.removeItem("twiggy_chat_history");
      sessionStorage.setItem("twiggy_account_mode", "true");
      if (saved) sessionStorage.setItem("twiggy_demo_profile", JSON.stringify(saved));
      else sessionStorage.removeItem("twiggy_demo_profile");
      setToken(result.token); setAccountMode(true); setProfileReady(!!saved);
      setCart(nextCart); setMessages([]); setTraces([]); setLastOrder(null);
      setPreview(null); setHighStage(false); sessionId.current = "";
      setPassword(""); setEmail(""); setSignupName(""); setAccountOpen(false); setNotice("");
      if (saved) {
        setProfile(saved);
        if (!saved.display_name) { setProfileDraft(saved); setProfileOpen(true); }
      }
      else { setProfileDraft(previous => ({ ...previous, address: "",
        display_name: result.display_name || previous.display_name || "" })); setProfileOpen(true); }
    } catch (error) { setAuthError(error instanceof Error ? error.message : "Authentication failed."); }
    finally { setConnecting(false); }
  }

  function signOut() {
    sessionStorage.removeItem("twiggy_demo_token");
    sessionStorage.removeItem("twiggy_demo_profile");
    sessionStorage.removeItem("twiggy_account_mode");
    sessionStorage.removeItem("twiggy_last_order");
    sessionStorage.removeItem("twiggy_chat_history");
    sessionStorage.removeItem("twiggy_group_id");
    sessionStorage.removeItem("twiggy_group_share_link");
    setToken(""); setAccountMode(false); setProfileReady(false);
    setMessages([]); setTraces([]); setCart({ items: [], total_paise: 0 });
    setGroupOrder(null);
    setLastOrder(null); setPreview(null); setHighStage(false); sessionId.current = "";
    setNotice("Signed out.");
  }

  async function sendMessage(value: string, action?: CardAction) {
    const text = value.trim();
    if (!text || busy) return;
    if (token && !profileReady) { setProfileOpen(true); return; }
    if (!token) {
      setDraft(text);
      setAuthAction("signup");
      setAuthError("");
      setAccountOpen(true);
      return;
    }
    const assistantId = crypto.randomUUID();
    skipScroll.current = !!action;
    const controller = new AbortController();
    request.current = controller;
    if (!sessionId.current) sessionId.current = crypto.randomUUID();
    if (!action) {
      setMessages(previous => [...previous,
        { id: crypto.randomUUID(), role: "user", text },
        { id: assistantId, role: "genie", text: "" },
      ]);
      setDraft("");
    }
    setCardFeedback(null);
    setBusy(true);
    setNotice("");
    setTraces([]);
    if (action?.kind === "browse") {
      // Browsing leaves the current checkout preview intact.
    } else if (preview && affirmativePhrases.has(checkoutPhrase(text))) {
      if (preview.total_paise > 200000) setHighStage(true);
      else { setPreview(null); setHighStage(false); }
    } else if (!(highStage && highTotalPhrases.has(checkoutPhrase(text)))) {
      setPreview(null);
      setHighStage(false);
    }
    const append = (part: string) => setMessages(previous => previous.map(m =>
      m.id === assistantId ? { ...m, text: m.text + part } : m));
    const onEvent = (event: ChatEvent) => {
      switch (event.type) {
        case "session": sessionId.current = event.session_id; break;
        case "delta": if (!action) append(event.text); break;
        case "interpretation":
          if (!action) setMessages(previous => previous.map(m =>
            m.id === assistantId ? { ...m, translation: event.english_text } : m));
          break;
        case "recommendations":
          setMessages(previous => previous.map(m => m.id === (action?.messageId ?? assistantId) ? { ...m, options: event.data,
            presentation: event.presentation, language: event.language ?? m.language,
            ...(action?.kind === "browse" ? { text: event.total ? `Showing ${event.offset + 1}–${event.offset + event.data.length} of ${event.total} matches.` : "No matching dishes in this view." } : {}),
            search: event.browseable === false ? undefined : { total: event.total, offset: event.offset, next_offset: event.next_offset, sort_by: event.sort_by, restaurant_id: event.restaurant_id } } : m));
          break;
        case "tool_start":
          setTraces(previous => [...previous, {
            id: crypto.randomUUID(), name: event.name, args: event.arguments, status: "running",
          }]);
          break;
        case "tool_end":
          setTraces(previous => {
            const index = previous.findIndex(t => t.name === event.name && t.status === "running");
            const status = event.status === "error" ? "error" : "done";
            if (index < 0) return [...previous, {
              id: crypto.randomUUID(), name: event.name, result: event.result, status,
            }];
            return previous.map((t, i) => i === index ? { ...t, result: event.result, status } : t);
          });
          break;
        case "cart":
          setCart(event.data); setPreview(null); setHighStage(false);
          if (event.data.items.length && action && action.kind !== "browse") setSidebarTab("cart");
          if (action && action.kind !== "browse") setCardFeedback({ messageId: action.messageId, dishId: action.dishId,
            text: action.kind === "replace" ? "Cart switched to this restaurant." : "Added to cart.", success: true });
          break;
        case "preview":
          setCart({ items: event.data.items, total_paise: event.data.total_paise });
          setPreviewHinglish(event.language === "hinglish");
          setSidebarTab("cart");
          setPreview(event.data); setHighStage(false); break;
        case "order":
          setLastOrder(event.data);
          setSidebarTab("orders");
          setHistoryVersion(v => v + 1);
          sessionStorage.setItem("twiggy_last_order", event.data.id);
          setPreview(null); setHighStage(false); break;
        case "order_selected":
          setLastOrder(event.data);
          setSidebarTab("orders");
          sessionStorage.setItem("twiggy_last_order", event.data.id); break;
        case "order_history":
          setSidebarTab("orders");
          setHistoryVersion(v => v + 1); break;
        case "error":
          if (action) setCardFeedback({ messageId: action.messageId, dishId: action.dishId,
            text: event.message, conflict: event.code === "different_restaurant" });
          else append(event.message);
          setTraces(previous => previous.map(t => t.status === "running" ? { ...t, status: "error" } : t));
          if (action?.kind !== "browse") { setPreview(null); setHighStage(false); }
          break;
      }
    };
    try {
      await streamChat(token, sessionId.current, text, onEvent, controller.signal, !!action,
        replyLanguage === "auto" ? undefined : replyLanguage);
    } catch (error) {
      if (!controller.signal.aborted) {
        if (action) setCardFeedback({ messageId: action.messageId, dishId: action.dishId, text: "Action failed. Check your cart before retrying." });
        else append(error instanceof Error ? error.message : "Unable to reach Genie.");
        setNotice("Check your cart and order status before retrying.");
      }
    } finally {
      request.current = null;
      try {
        if (action?.kind !== "browse") setCart(await apiJson<Cart>("/api/cart", token));
      } catch {
        setNotice("Could not refresh the cart. Check the backend connection.");
      } finally {
        setBusy(false);
      }
    }
  }

  async function changeQuantity(dishId: string, quantity: number) {
    if (!token || busy) return;
    setBusy(true);
    setNotice("");
    try {
      const next = await apiJson<Cart>(`/api/cart/items/${encodeURIComponent(dishId)}`, token, {
        method: "PATCH", body: JSON.stringify({ quantity }),
      });
      setCart(next);
      setPreview(null);
      setHighStage(false);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not update the cart.");
    } finally { setBusy(false); }
  }

  function addDish(messageId: string, dish: DishOption) {
    if (groupOrder?.status === "OPEN" && token) {
      setBusy(true);
      setCardFeedback(null);
      apiJson<GroupOrder>(`/api/group-orders/${encodeURIComponent(groupOrder.id)}/items`, token, {
        method: "POST",
        body: JSON.stringify({ dish_id: dish.id, quantity: 1 }),
      }).then(updated => {
        setGroupOrder(updated);
        setSidebarTab("group");
        setCardFeedback({ messageId, dishId: dish.id, text: "Added to the group order.", success: true });
      }).catch(error => {
        setCardFeedback({ messageId, dishId: dish.id,
          text: error instanceof Error ? error.message : "Could not add this dish to the group." });
      }).finally(() => setBusy(false));
      return;
    }
    if (cart.restaurant_id && cart.restaurant_id !== dish.restaurant_id) {
      setCardFeedback({ messageId, dishId: dish.id, conflict: true,
        text: "This dish is from a different restaurant. Your current cart is unchanged." });
      return;
    }
    void sendMessage(`Add dish ${dish.id} to my cart`, { kind: "add", messageId, dishId: dish.id });
  }

  async function showContextualSuggestions() {
    if (!token || !profileReady) {
      openAccount("signup");
      return;
    }
    setContextLoading(true);
    setNotice("");
    try {
      const result = await apiJson<ContextualSuggestions>("/api/recommendations/contextual", token);
      const weatherText = result.weather
        ? ` Current weather: ${result.weather.condition}, ${result.weather.temperature_c}°C.`
        : ` ${result.weather_notice || "Weather is unavailable; suggestions use local time and your profile."}`;
      const attribution = result.attribution ? ` ${result.attribution}.` : "";
      const text = result.dishes.length
        ? `Ideas for ${result.meal_period} in ${result.city} at ${result.local_time}.${weatherText}${attribution}`
        : `No dishes match your saved preferences and budget for ${result.city}.${weatherText}${attribution}`;
      setMessages(previous => [...previous, {
        id: crypto.randomUUID(), role: "genie", text, options: result.dishes,
        presentation: "recommend", language: "english", weatherAttribution: !!result.attribution,
      }]);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not load suggestions right now.");
    } finally { setContextLoading(false); }
  }

  function openProfile() {
    setProfileDraft({ ...profile, allergens: [...profile.allergens] });
    setProfileError("");
    setProfileOpen(true);
  }

  function openAccount(action: "login" | "signup") {
    setAuthAction(action);
    setAuthError("");
    setAccountOpen(true);
  }

  const latestSearchId = messages.filter(m => m.search).slice(-1)[0]?.id;

  return (
    <div className="workspace">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand"><span className="brand-mark"><Icon name="leaf" size={25}/></span>
            <span>twiggy<span className="brand-dot">.</span></span></div>
          <div className="nav-divider"/>
          <span className="nav-product"><Icon name="sparkle" size={17}/> Genie workspace</span>
          <div className="header-account-actions">
            <button className="profile-button" onClick={() => token ? openProfile() : openAccount("signup")} disabled={busy}>
              <span className="profile-icon"><Icon name="user" size={17}/></span>
              <span className="profile-button-name">{token ? (profile.display_name || profile.city) : "Create account"}</span>
            </button>
            <button className="profile-button auth-button" disabled={busy} onClick={() => {
              if (token) signOut();
              else openAccount("login");
            }}>{token ? "Sign out" : "Sign in"}</button>
          </div>
        </div>
      </header>

      <main className="main-wrap">
        <section className="hero">
          <div className="hero-copy">
            <div className="eyebrow"><span className="eyebrow-dot"/> TWIGGY FOOD CONCIERGE</div>
            <h1>{accountMode && profile.display_name ? `Hi, ${profile.display_name}` : "Meet Genie"}<span className="hero-period">.</span></h1>
            <p>Discover a meal, shape your cart, and place a simulated order through conversation.</p>
          </div>
          <PlateArtwork/>
        </section>

        {notice && <div className="notice" role="status">{notice}</div>}
        <div className="workspace-grid">
          <section className="chat-card panel" aria-label="Genie conversation">
            <div className="panel-heading chat-heading">
              <div className="heading-icon"><Icon name="sparkle" size={21}/></div>
              <div><h2>Genie chat</h2><p>Food discovery and ordering</p></div>
              <span className="status-pill"><span/> {token ? "Connected" : "Sign in required"}</span>
            </div>
            <div className="messages" aria-live="polite">
              <div className="message-row">
                <div className="avatar genie-avatar"><Icon name="sparkle" size={19}/></div>
                <div className="message-body">
                  <div className="message-label">GENIE</div>
                  <div className="bubble genie-bubble">
                    {accountMode && profile.display_name ? `Hi ${profile.display_name}, I’m Genie. ` : "Hi, I’m Genie. "}Tell me what you’re craving, and I’ll help you find something that fits your preferences.
                  </div>
                </div>
              </div>
              {(profileReady ? messages : []).map(m => <div className={`message-row ${m.role === "user" ? "user-row" : ""}`} key={m.id}>
                <div className={`avatar ${m.role === "user" ? "user-avatar" : "genie-avatar"}`}>
                  <Icon name={m.role === "user" ? "user" : "sparkle"} size={18}/>
                </div>
                <div className="message-body">
                  <div className="message-label">{m.role === "user" ? "YOU" : "GENIE"}</div>
                  <div className={`bubble ${m.role === "user" ? "user-bubble" : "genie-bubble"}`}>
                    {m.text ? (m.role === "genie" ? <FormattedMessage text={m.text}/> : m.text) : <span className="thinking">Working on it…</span>}
                  </div>
                  {m.weatherAttribution && <a className="weather-attribution" href="https://open-meteo.com/"
                    target="_blank" rel="noreferrer">Weather data by Open-Meteo</a>}
                  {m.translation && <details className="dish-details"><summary>English interpretation</summary>
                    <p>{m.translation}</p></details>}
                  {m.options && <div className="dish-options">{m.options.map((d, index) => <article className="dish-option" key={d.id}>
                    <div className="dish-option-main"><div>
                      {m.presentation === "recommend" && (m.search?.offset ?? 0) === 0 && index < 3 &&
                        <small className="pick-badge">{m.language === "hinglish" ? "Genie ki pick" : "Genie’s pick"}</small>}
                      <strong>{d.name}</strong><p>{d.restaurant_name} · {d.veg_type === "nonveg" ? "Non-veg" : d.veg_type}</p>
                      <small>Prep {d.prep_minutes} min{d.rating != null ? ` · ★ ${d.rating}` : ""}</small></div>
                      {d.why_recommended && d.why_recommended.length > 0 && <div className="recommendation-reasons">
                        <strong>Why this matches</strong>
                        <ul>{d.why_recommended.slice(0, 2).map(reason => <li key={reason}>{reason}</li>)}</ul>
                      </div>}
                      <details className="dish-details"><summary>View dish details</summary>
                        <dl><div><dt>Diet</dt><dd>{d.veg_type}</dd></div>
                          <div><dt>Jain-friendly</dt><dd>{d.jain_friendly ? "Yes" : "Not marked"}</dd></div>
                          <div><dt>Spice level</dt><dd>{d.spice_level != null ? `${d.spice_level}/5` : "Not listed"}</dd></div>
                          <div><dt>Allergens</dt><dd>{d.allergens == null ? "Unknown" : d.allergens.length ? d.allergens.join(", ").replaceAll("_", " ") : "None listed"}</dd></div>
                          <div><dt>Dish ID</dt><dd>{d.id}</dd></div></dl>
                        {d.why_recommended && d.why_recommended.length > 2 && <ul className="extra-reasons">
                          {d.why_recommended.slice(2).map(reason => <li key={reason}>{reason}</li>)}
                        </ul>}
                        {m.id === latestSearchId && <button className="detail-browse" disabled={busy}
                          onClick={() => sendMessage(`Browse restaurant ${d.restaurant_id}`, { kind: "browse", messageId: m.id })}>More from this restaurant</button>}
                      </details>
                      {cardFeedback?.messageId === m.id && cardFeedback.dishId === d.id && <div className={`card-feedback ${cardFeedback.success ? "success" : ""}`} role="status">
                        <p>{cardFeedback.text}</p>
                        {cardFeedback.conflict && <div className="feedback-actions">
                          {cart.restaurant_id && latestSearchId && <button disabled={busy} onClick={() => sendMessage(`Browse restaurant ${cart.restaurant_id}`, { kind: "browse", messageId: latestSearchId })}>Browse cart restaurant</button>}
                          {cart.version != null && <button disabled={busy} onClick={() => sendMessage(`Replace cart with dish ${d.id} at version ${cart.version}`, { kind: "replace", messageId: m.id, dishId: d.id })}>Replace all cart items with this dish</button>}
                        </div>}
                      </div>}
                    </div>
                    <div className="dish-option-action"><strong>{rupees(d.price_paise)}</strong>
                      <button disabled={busy} onClick={() => addDish(m.id, d)}>
                        {groupOrder?.status === "OPEN" ? "Add to group" : "Add to cart"}
                      </button></div>
                  </article>)}
                    {cardFeedback?.messageId === m.id && !cardFeedback.dishId && <div className="card-feedback" role="status">{cardFeedback.text}</div>}
                    {m.search && m.id === latestSearchId && <div className="search-controls">
                      <div className="search-sort" aria-label="Sort results">
                        <button disabled={busy || m.search.sort_by === "rating"} onClick={() => sendMessage("Sort results by rating", { kind: "browse", messageId: m.id })}>Highest rated</button>
                        <button disabled={busy || m.search.sort_by === "price"} onClick={() => sendMessage("Sort results by price", { kind: "browse", messageId: m.id })}>Lowest price</button>
                        {m.search.restaurant_id && <button disabled={busy} onClick={() => sendMessage("Show all restaurants", { kind: "browse", messageId: m.id })}>All restaurants</button>}
                      </div>
                      <div className="search-pages">
                        <button disabled={busy || m.search.offset === 0} onClick={() => sendMessage("Show previous results", { kind: "browse", messageId: m.id })}>Previous</button>
                        <span>{m.options.length ? `${m.search.offset + 1}–${m.search.offset + m.options.length} of ${m.search.total}` : `${m.search.total} matches`}</span>
                        <button disabled={busy || m.search.next_offset === null} onClick={() => sendMessage("Show next results", { kind: "browse", messageId: m.id })}>Next</button>
                      </div>
                    </div>}
                  </div>}
                </div>
              </div>)}
              <div ref={chatEnd}/>
            </div>
            <div className="composer-area">
              {messages.length === 0 && <div className="suggestions">
                {suggestions.map(s => <button key={s} onClick={() => sendMessage(s)} disabled={busy}>
                  {s}<Icon name="arrow" size={14}/>
                </button>)}
              </div>}
              <button className="contextual-suggestions" disabled={busy || contextLoading}
                onClick={showContextualSuggestions}>
                {contextLoading ? "Checking today's context…" : "Suggest something for right now"}
              </button>
              <form className="composer" onSubmit={e => {
                e.preventDefault();
                void sendMessage(draft);
              }}>
                <input aria-label="Message Genie" placeholder="Ask Genie about food or your cart…"
                  value={draft} maxLength={4000} onChange={e => {
                    setDraft(e.target.value);
                  }} disabled={busy}/>
                <button className="send-button" type="submit" aria-label="Send message" disabled={busy || !draft.trim()}>
                  <Icon name="send" size={19}/>
                </button>
              </form>
              <VoiceInput disabled={busy} onTranscript={text => {
                setDraft(previous => [previous, text].filter(Boolean).join(" ").slice(0, 4000));
              }}>
              <label className="reply-language">Reply language
                <select value={replyLanguage} disabled={busy} onChange={e =>
                  setReplyLanguage(e.target.value as "auto" | "english" | "hinglish")}>
                  <option value="auto">Auto</option><option value="hinglish">Hindi / Hinglish</option>
                  <option value="english">English</option>
                </select>
              </label>
              </VoiceInput>
              <div className="composer-hint">Sign in or create an account to chat and save your food preferences.</div>
            </div>
          </section>

          <aside className="side-column workspace-sidebar panel" aria-label="Workspace tools">
            <nav className="sidebar-tabs" aria-label="Workspace panels">
              {([["cart", "Cart"], ["orders", "Orders"], ["activity", "Activity"], ["group", "Group"]] as const).map(([key, label]) =>
                <button key={key} type="button" aria-pressed={sidebarTab === key}
                  onClick={() => setSidebarTab(key)}>{label}</button>)}
            </nav>
            <div className="sidebar-content" ref={sidebarContent}>
            <div hidden={sidebarTab !== "cart"}>
            <section className="panel cart-panel">
              <div className="panel-heading">
                <div className="heading-icon peach"><Icon name="cart" size={20}/></div>
                <div><h2>Live cart</h2><p>Current order summary</p></div>
                <span className="count-pill">{cart.items.reduce((n, i) => n + i.quantity, 0)}</span>
              </div>
              {cart.items.length === 0 ? <div className="empty-cart">
                <div className="empty-icon"><Icon name="bowl" size={29}/></div>
                <strong>Your cart is empty</strong>
                <p>Ask Genie to find a dish and add it to your cart.</p>
              </div> : <div className="cart-items">
                {cart.items.map(item => <div className="cart-line" key={item.dish_id}>
                  <div><strong>{item.name}</strong><p>{rupees(item.subtotal_paise)}</p></div>
                  <div className="quantity-control">
                    <button aria-label={`Remove one ${item.name}`} disabled={busy}
                      onClick={() => changeQuantity(item.dish_id, item.quantity - 1)}><Icon name="minus" size={14}/></button>
                    <span>{item.quantity}</span>
                    <button aria-label={`Add one ${item.name}`} disabled={busy}
                      onClick={() => changeQuantity(item.dish_id, item.quantity + 1)}><Icon name="plus" size={14}/></button>
                  </div>
                </div>)}
              </div>}
              <div className="cart-total"><span>Cart total</span><strong>{rupees(cart.total_paise)}</strong></div>
              <div className="cart-budget"><span>Default budget {rupees(profile.budget * 100)}</span>
                <strong>{cart.total_paise > profile.budget * 100
                  ? `${rupees(cart.total_paise - profile.budget * 100)} over budget`
                  : `${rupees(profile.budget * 100 - cart.total_paise)} remaining`}</strong></div>
              {cart.items.length > 0 && <div className="cart-checkout">
                {!preview ? <button className="primary-button" disabled={busy} onClick={() => sendMessage("preview my order")}>Review order</button> : <div className="preview-box">
                  <div className="preview-title"><Icon name="bowl" size={19}/> {previewHinglish ? "Aapka order preview" : "Order preview"}</div>
                  {preview.restaurant && <div className="preview-details"><strong>{preview.restaurant.name}</strong>
                    <span>{preview.restaurant.cuisine}</span>
                    {preview.restaurant.description && <p className="restaurant-description">{preview.restaurant.description}</p>}</div>}
                  {preview.delivery_address && <div className="preview-details"><small>{previewHinglish ? "Delivery address" : "Deliver to"}</small><strong>{preview.delivery_address}</strong></div>}
                  {preview.items.map(item => <div className="preview-line" key={item.dish_id}>
                    <span>{item.quantity} × {item.name}<small className="preview-item-meta">{rupees(item.unit_price_paise)} {previewHinglish ? "prati item" : "each"}
                      {item.prep_minutes != null ? ` · Prep ${item.prep_minutes} min` : ""}</small></span>
                    <strong>{rupees(item.subtotal_paise)}</strong></div>)}
                  <div className="preview-total"><span>Total</span><strong>{rupees(preview.total_paise)}</strong></div>
                  <p><Icon name="clock" size={14}/> {previewHinglish ? "Valid until" : "Expires"} {new Date(preview.expires_at).toLocaleTimeString()}</p>
                  {preview.total_paise > 200000 && <p>{previewHinglish ? "Is total ke liye dobara confirmation chahiye." : "A second confirmation is required for this total."}</p>}
                  <button className="primary-button" disabled={busy} onClick={() => sendMessage(highStage ? "confirm high total" : "yes")}>
                    {highStage ? (previewHinglish ? "Dobara confirm karein" : "Reconfirm high total") : preview.total_paise > 200000
                      ? (previewHinglish ? "Dobara confirm karein" : "Continue to reconfirmation")
                      : (previewHinglish ? "Order confirm karein" : "Confirm simulated order")}</button>
                  <button className="cancel-checkout" disabled={busy} onClick={() => sendMessage("don't order")}>Keep cart, cancel checkout</button>
                </div>}
              </div>}
            </section>
            </div>
            <div hidden={sidebarTab !== "orders"}>
            {lastOrder && token && <OrderTracker key={lastOrder.id} order={lastOrder} token={token}
              onCancelled={() => setHistoryVersion(v => v + 1)}/>}
            {token && profileReady && <OrderHistory token={token} selectedId={lastOrder?.id}
              refreshKey={historyVersion} onSelect={order => {
                setLastOrder(order); sessionStorage.setItem("twiggy_last_order", order.id);
                sidebarContent.current?.scrollTo({ top: 0, behavior: "smooth" });
              }}/>}
            {!token && <p className="sidebar-empty">Sign in or create an account to see orders.</p>}
            </div>

            <div hidden={sidebarTab !== "activity"}>
            <section className="panel trace-panel">
              <div className="panel-heading">
                <div className="heading-icon blue"><Icon name="activity" size={20}/></div>
                <div><h2>Tool activity</h2><p>Genie’s latest actions</p></div>
              </div>
              {traces.length === 0 ? <div className="trace-empty">
                Tool calls will appear here as Genie searches and updates your cart.
              </div> : <div className="trace-list">
                {traces.map(trace => <details key={trace.id} className="trace-item">
                  <summary><span className={`trace-dot ${trace.status}`}/><span>{trace.name}</span>
                    <small>{trace.status}</small></summary>
                  <pre>{JSON.stringify({ arguments: trace.args, result: trace.result }, null, 2)}</pre>
                </details>)}
              </div>}
            </section>
            </div>
            <div hidden={sidebarTab !== "group"}>
              <GroupOrderPanel token={token} profileReady={profileReady} group={groupOrder}
                onGroupChange={setGroupOrder} onRequireAccount={() => openAccount("signup")}/>
            </div>
            </div>
          </aside>
        </div>
        <footer className="footer"><span>Twiggy Genie</span><span>Simulated ordering workspace</span></footer>
      </main>

      {accountOpen && <div className="modal-backdrop" onClick={() => !connecting && setAccountOpen(false)}>
        <section className="profile-modal account-modal" role="dialog" aria-modal="true" aria-labelledby="account-title" onClick={e => e.stopPropagation()}>
          <div className="modal-heading"><div className="heading-icon"><Icon name="user"/></div>
            <button className="close-button" aria-label="Close" disabled={connecting} onClick={() => setAccountOpen(false)}><Icon name="close"/></button></div>
          <h2 id="account-title">{authAction === "login" ? "Sign in" : "Create account"}</h2>
          <p>{authAction === "login" ? "Welcome back. Sign in to access your food preferences and orders." : "Create your Twiggy account to personalize your food experience."}</p>
          <form onSubmit={authenticate}>
            {authAction === "signup" && <label>Your name<input required maxLength={100} autoComplete="name"
              placeholder="What should Genie call you?" value={signupName} onChange={e => setSignupName(e.target.value)}/></label>}
            <label>Email<input type="email" required autoComplete="email" value={email} onChange={e => setEmail(e.target.value)}/></label>
            <label>Password<span className="password-field"><input type={showPassword ? "text" : "password"} required minLength={8} autoComplete={authAction === "login" ? "current-password" : "new-password"} value={password} onChange={e => setPassword(e.target.value)}/>
              <button type="button" aria-label={showPassword ? "Hide password" : "Show password"} onClick={() => setShowPassword(!showPassword)}>{showPassword ? "Hide" : "Show"}</button></span></label>
            {authError && <div className="notice" role="status">{authError}</div>}
            <button className="primary-button" type="submit" disabled={connecting}>{connecting ? "Please wait…" : authAction === "login" ? "Sign in" : "Create account"}</button>
            <button type="button" className="auth-switch" disabled={connecting} onClick={() => {
              setAuthAction(authAction === "login" ? "signup" : "login"); setAuthError(""); setShowPassword(false);
            }}>{authAction === "login" ? "Create an account" : "Already have an account? Sign in"}</button>
          </form>
        </section>
      </div>}
      {profileOpen && <div className="modal-backdrop" onClick={() => !connecting && setProfileOpen(false)}>
        <section className="profile-modal" role="dialog" aria-modal="true" aria-labelledby="profile-title"
          onClick={e => e.stopPropagation()}>
          <div className="modal-heading"><div className="heading-icon"><Icon name="user"/></div>
            <button className="close-button" aria-label="Close" disabled={connecting}
              onClick={() => setProfileOpen(false)}><Icon name="close"/></button></div>
          <h2 id="profile-title">Your profile</h2>
          <p>Set your delivery address and food preferences.</p>
          <form onSubmit={connectProfile}>
            <label>Your name<input required maxLength={100} autoComplete="name" placeholder="Name Genie should use"
              value={profileDraft.display_name ?? ""} onChange={e => setProfileDraft({ ...profileDraft, display_name: e.target.value })}/></label>
            <label>City<select value={profileDraft.city} onChange={e => setProfileDraft({ ...profileDraft, city: e.target.value })}>
              {cities.map(city => <option key={city}>{city}</option>)}
            </select></label>
            <label>Delivery address<input required maxLength={500} autoComplete="street-address" placeholder="House, street and locality" value={profileDraft.address ?? ""}
              onChange={e => setProfileDraft({ ...profileDraft, address: e.target.value })}/></label>
            <label>Diet<select value={profileDraft.diet} onChange={e => setProfileDraft({ ...profileDraft, diet: e.target.value as UserProfile["diet"] })}>
              {diets.map(diet => <option key={diet} value={diet}>{diet === "nonveg" ? "Non vegetarian" : diet === "veg" ? "Vegetarian" : diet === "jain" ? "Jain" : "Eggetarian"}</option>)}
            </select></label>
            <label>Default budget in rupees<input type="number" min="1" required value={profileDraft.budget}
              onChange={e => setProfileDraft({ ...profileDraft, budget: Number(e.target.value) })}/></label>
            <fieldset><legend>Exclude allergens</legend><div className="allergen-list">
              {["peanut", "tree_nut", "dairy", "egg", "soy", "gluten", "shellfish"].map(a =>
                <label key={a}><input type="checkbox" checked={profileDraft.allergens.includes(a)}
                  onChange={e => setProfileDraft({ ...profileDraft, allergens: e.target.checked
                    ? [...profileDraft.allergens, a] : profileDraft.allergens.filter(x => x !== a) })}/>
                  {a.replace("_", " ")}</label>)}
            </div></fieldset>
            {profileError && <div className="notice" role="alert">{profileError}</div>}
            <button className="primary-button" disabled={connecting} type="submit">
              {connecting ? "Saving…" : "Save profile"} <Icon name="arrow" size={17}/>
            </button>
          </form>
        </section>
      </div>}
    </div>
  );
}
