"""Genie chat orchestration. Commerce rules live in app.commerce."""

import asyncio
import json
import ast
import logging
import re
import unicodedata
from time import monotonic
from difflib import SequenceMatcher
from dataclasses import asdict, dataclass, field
from threading import RLock
from typing import Literal
from uuid import UUID
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_groq import ChatGroq
from groq import RateLimitError
from langgraph.prebuilt import create_react_agent
from app.agent.prompts import GENIE_SYSTEM_PROMPT
from app.agent import interpretation
from app.agent.explanations import explain_dishes
from app.agent.order_insights import (
    frequent_dish_add_index, order_insight_request, history_reply, frequent_reply,
)
from app.agent.smart_reorder import reorder_request, reorder_reply
from app.commerce import service
from app.commerce.catalog import (
    find_eligible_dishes, get_restaurant_menu, load_city_catalog, search_for_profile,
    search_restaurants_serving_nonveg, search_terms,
)
from app.commerce.domain import CommerceError, DifferentRestaurantError, normalize_diet_label
from app.config import settings
from app.telemetry import TimingCallback, collect_metrics, current_metrics

logger = logging.getLogger(__name__)
_effective_rpm = settings.groq_requests_per_minute
if settings.groq_tokens_per_minute is not None:
    _effective_rpm = min(
        _effective_rpm,
        settings.groq_tokens_per_minute / settings.groq_tokens_per_request_reservation,
    )
_groq_limiter = InMemoryRateLimiter(
    requests_per_second=_effective_rpm / 60,
    max_bucket_size=1,
)
@dataclass
class ChatSession:
    messages: list = field(default_factory=list)
    pending_preview: dict | None = None
    pending_reorder: dict | None = None
    awaiting_high_confirmation: bool = False
    awaiting_preview: bool = False
    extra_allergens: set[str] = field(default_factory=set)
    required_diets: set[str] = field(default_factory=set)
    eta_confirmation_required: bool = False
    eta_accepted: bool = False
    last_search: dict | None = None
    last_frequent_dishes: list[dict] = field(default_factory=list)
    last_frequent_dishes_after_messages: int | None = None
    hinglish: bool = False
    language_budget: int | None = None
    language_min_spice: int | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


# Development storage for a single backend process.
_sessions: dict[tuple[str, str], ChatSession] = {}


def get_session(user_id: str, session_id: str) -> ChatSession:
    key = (user_id, session_id)
    if key not in _sessions:
        _sessions[key] = ChatSession()
    return _sessions[key]


def explicit_rupee_budget(text: str) -> int | None:
    match = re.search(
        r"\b(?:under|below|up to|at most|budget(?: of)?)\s*(?:₹|rs\.?\s*|inr\s*)?"
        r"(\d{1,7})(?!\d)(?!\s*(?:minutes?|mins?|hours?|hrs?)\b)",
        text, re.IGNORECASE,
    )
    return int(match.group(1)) if match and int(match.group(1)) > 0 else None


def delivery_minutes(text: str) -> int | None:
    match = re.search(
        r"\b(?:arriv\w*|deliver\w*)\s+(?:in|within|under|by)\s+(\d{1,3})\s*(?:minutes?|mins?)\b",
        text, re.IGNORECASE,
    )
    return int(match.group(1)) if match and int(match.group(1)) > 0 else None


def make_tools(user_id: str, session: ChatSession, request_text: str = ""):
    # Read-only data lasts for this turn only. Cart/order operations always
    # reload and validate against the database.
    catalog_lock = RLock()
    profile = None
    catalog_data = None
    menus = {}
    stated_budget = explicit_rupee_budget(request_text) or session.language_budget

    def get_catalog():
        nonlocal profile, catalog_data
        with catalog_lock:
            if profile is None:
                profile = service.get_profile(user_id)
            if catalog_data is None:
                catalog_data = load_city_catalog(profile.city)
            return profile, catalog_data

    def invalidate_preview():
        session.pending_preview = None
        session.awaiting_high_confirmation = False

    def constraints():
        with catalog_lock:
            return {"extra_allergens": tuple(session.extra_allergens),
                    "required_diets": tuple(session.required_diets)}

    @tool
    def search_dishes(query: str | None = None, cuisine: str | None = None,
                      max_price: int | None = None, min_spice: int | None = None,
                      diet: str | None = None, excluded_allergens: list[str] | None = None,
                      quantity: int = 1, max_total: int | None = None,
                      max_prep_minutes: int | None = None, max_eta: int | None = None,
                      lat: float | None = None, lng: float | None = None,
                      offset: int = 0, sort_by: str = "rating") -> dict:
        """Find eligible dishes. Use query for a dish name only, diet and excluded_allergens
        for restrictions, cuisine for restaurant category, and max_total for the full
        quantity in rupees. ETA requires actual delivery coordinates. Use next_offset
        for more matches. Spice ranges from 0 to 5.
        """
        try:
            # Tool prices are rupees. Respect an explicit user ceiling even
            # when the model supplies a larger, possibly paise-denominated value.
            price_limit = min(max_price, stated_budget) if max_price and stated_budget else (
                stated_budget if stated_budget is not None else max_price
            )
            total_limit = min(max_total, stated_budget) if max_total and stated_budget else (
                stated_budget if stated_budget is not None else max_total
            )
            spice_limit = min_spice
            if session.language_min_spice is not None:
                spice_limit = max(spice_limit or 0, session.language_min_spice)
            if (re.search(r"\bspicy\b", request_text, re.I)
                    and not re.search(r"\b(?:less|not|mild|avoid)\b", request_text, re.I)):
                spice_limit = max(spice_limit or 0, 3)
            eta_limit = delivery_minutes(request_text) or max_eta
            # Coordinates supplied by the model are not evidence of a
            # delivery location. Require explicit coordinate labels in input.
            if not (re.search(r"\b(?:lat|latitude)\b", request_text, re.I)
                    and re.search(r"\b(?:lng|lon|longitude)\b", request_text, re.I)):
                lat, lng = None, None
            _, _, extra, diets = search_terms(query, cuisine, excluded_allergens or [])
            if diet:
                diets.add(normalize_diet_label(diet))
            diets = {normalize_diet_label(label) for label in diets}
            current_profile, snapshot = get_catalog()
            with catalog_lock:
                restrictions = constraints()
                all_extra = set(restrictions["extra_allergens"]) | {a.strip().lower() for a in extra}
                all_diets = set(restrictions["required_diets"]) | diets
                result = find_eligible_dishes(
                    current_profile, query=query, cuisine=cuisine,
                    max_price=price_limit, min_spice=spice_limit, offset=offset, catalog_data=snapshot,
                    excluded_allergens=list(all_extra), required_diets=all_diets,
                    veg_type="nonveg" if diet and normalize_diet_label(diet) == "nonveg" else None,
                    quantity=quantity, max_total=total_limit, max_prep_minutes=max_prep_minutes,
                    max_eta=eta_limit, lat=lat, lng=lng,
                    sort_by=sort_by, page_size=SEARCH_PAGE_SIZE,
                )
                result["sort_by"] = sort_by
                explain_dishes(result["dishes"], current_profile, diets=all_diets, excluded=all_extra,
                               budget=stated_budget, hinglish=session.hinglish)
                session.extra_allergens.update(all_extra)
                session.required_diets.update(all_diets)
                return result
        except CommerceError as exc:
            return {"error": str(exc), "allowed_diets": ["veg", "jain", "eggetarian", "nonveg"]}

    @tool
    def search_restaurants(cuisine: str | None = None, max_price: int | None = None,
                           min_rating: float = 0,
                           serves_dish_type: Literal["nonveg"] | None = None) -> dict:
        """Find open restaurants. max_price is rupees per dish.
        Set serves_dish_type='nonveg' only to list restaurants with non-veg menu
        items; this does not change dietary restrictions for adding or ordering.
        """
        current_profile, snapshot = get_catalog()
        if serves_dish_type == "nonveg":
            return search_restaurants_serving_nonveg(
                current_profile, extra_allergens=session.extra_allergens,
                cuisine=cuisine, max_price=max_price, min_rating=min_rating,
                catalog_data=snapshot,
            )
        return search_for_profile(current_profile, cuisine=cuisine,
                                  max_price=max_price, min_rating=min_rating, catalog_data=snapshot)

    @tool
    def get_menu(restaurant_id: str) -> dict:
        """Get a restaurant's menu by its ID."""
        with catalog_lock:
            try:
                if restaurant_id not in menus:
                    if catalog_data is not None and any(
                        r.id == restaurant_id for r in catalog_data[0]
                    ):
                        menus[restaurant_id] = {
                            "restaurant_id": restaurant_id,
                            "dishes": [asdict(d) for d in catalog_data[1]
                                       if d.restaurant_id == restaurant_id],
                        }
                    else:
                        menus[restaurant_id] = get_restaurant_menu(restaurant_id)
                return menus[restaurant_id]
            except CommerceError as exc:
                return {"error": str(exc)}

    @tool
    def add_to_cart(dish_id: str, quantity: int = 1) -> dict:
        """Add an eligible dish to the user's cart."""
        if session.eta_confirmation_required and not session.eta_accepted:
            return {"error": "Delivery ETA is unknown. Ask the user to accept the uncertainty before adding."}
        invalidate_preview()
        cart = service.add_item(user_id, dish_id, quantity, **constraints())
        session.awaiting_preview = True
        return cart

    @tool
    def set_quantity(dish_id: str, quantity: int) -> dict:
        """Set an existing cart item's quantity. Zero removes the item."""
        invalidate_preview()
        return service.set_quantity(user_id, dish_id, quantity, **constraints())

    @tool
    def view_cart() -> dict:
        """Get the current cart and total in paise."""
        return service.get_cart(user_id)

    @tool
    def preview_order() -> dict:
        """Preview the current cart and request confirmation before ordering."""
        if session.eta_confirmation_required and not session.eta_accepted:
            return {"error": "Ask the user to accept the unknown delivery ETA before previewing."}
        preview = service.create_preview(user_id, **constraints())
        session.pending_preview = preview
        session.awaiting_preview = False
        session.awaiting_high_confirmation = False
        # The UI receives the full preview separately. Keep the address and
        # untrusted restaurant description out of the model's tool context.
        model_preview = {key: preview[key] for key in ("items", "total_paise", "expires_at")}
        return json.loads(json.dumps(model_preview, default=str))

    @tool
    def track_order(order_id: str) -> dict:
        """Get the status of an existing order."""
        result = service.track_order(user_id, str(UUID(order_id)))
        return json.loads(json.dumps(result, default=str))

    # Order submission happens in run_genie after a user confirmation.
    return [search_dishes, search_restaurants, get_menu, add_to_cart, set_quantity,
            view_cart, preview_order, track_order]


def text_content(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block.get("text", "") for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


def structured_result(content):
    """Decode tool output for evaluation and UI consumers."""
    if isinstance(content, list) and content and all(
        isinstance(block, dict) and block.get("type") == "text" for block in content
    ):
        content = text_content(content)
    if isinstance(content, (dict, list)):
        return content
    if isinstance(content, str):
        try:
            return json.loads(content)
        except (ValueError, TypeError):
            try:
                value = ast.literal_eval(content)
                return value if isinstance(value, (dict, list)) else None
            except (ValueError, SyntaxError):
                return None
    return None


def allergen_blocked_search_reply(result, hinglish: bool = False) -> str | None:
    if not isinstance(result, dict) or result.get("dishes"):
        return None
    blocked = result.get("blocked_reasons")
    if not isinstance(blocked, dict) or not blocked.get("Dish contains an excluded allergen"):
        return None
    if hinglish:
        return ("Jo matching dishes mile, woh aapki saved allergen restrictions se conflict karte hain, "
                "isliye main unhe add nahi karunga. Kya main un restrictions ko avoid karne wale options dhoondhun?")
    return ("The matching dishes conflict with your saved allergen restrictions, so I won't add them. "
            "Would you like me to look for options that avoid those allergens?")


def usage_event(model: str, calls: int, usage: list[dict]) -> dict:
    complete = len(usage) == calls and all(
        isinstance(u.get("input_tokens"), int) and isinstance(u.get("output_tokens"), int)
        for u in usage
    )
    return {
        "type": "usage", "model": model, "model_calls": calls,
        "complete": complete,
        "input_tokens": sum(u["input_tokens"] for u in usage) if complete else None,
        "output_tokens": sum(u["output_tokens"] for u in usage) if complete else None,
        "cached_input_tokens": sum(
            (u.get("input_token_details") or {}).get("cache_read", 0) or 0 for u in usage
        ) if complete else None,
    }


def broad_diet_request(text: str):
    """Recognize simple diet-only requests without discarding other constraints."""
    match = re.fullmatch(
        r"(?:(?:get|find|show) me (?:a |an )?)?(?:(light) )?"
        r"(jain|vegetarian|veg|eggetarian) (?:food|lunch|dinner|meal)"
        r"(?:,\s*(gluten|dairy|peanut|soy|egg|shellfish) free)?[.!?]?",
        text.strip(), re.IGNORECASE,
    )
    if not match:
        return None
    light, diet, allergen = match.groups()
    return {"diet": normalize_diet_label(diet),
            "excluded_allergens": [allergen.lower()] if allergen else [],
            "light": bool(light)}


def simple_food_search(text: str):
    """Recognize a complete, simple request without dropping extra constraints."""
    match = re.fullmatch(
        r"(?:find|show(?: me)?|list)(?: me)?\s+"
        r"(non[ -]?vegetarian|non[ -]?veg|vegetarian|veg|jain|eggetarian)\s+food"
        r"(?:\s+(?:under|below|up to|at most)\s*(?:₹|rs\.?|inr)?\s*(\d{1,7}))?[.!?]?",
        text.strip(), re.I,
    )
    if not match:
        return None
    label, budget = match.groups()
    diet = normalize_diet_label(label)
    return diet, int(budget) if budget else None


def nonveg_restaurant_listing_request(text: str) -> bool:
    return bool(
        re.search(r"\brestaurants?\b", text, re.I)
        and re.search(r"\bnon[ -]?veg(?:etarian)?\b", text, re.I)
        and re.search(r"\b(?:serves?|serving|offers?|provides?|delivers?|has|have)\b", text, re.I)
        and not re.search(r"\b(?:order|add|cart|checkout|place)\b", text, re.I)
    )


def translated_broad_search(parsed):
    """Recover a broad search only when the whole translation fits known constraints."""
    if not parsed or parsed.intent != "other":
        return False
    match = re.fullmatch(
        r"(?:(?:(?:can|could|would) you (?:please )?(?:show|find|list|suggest|recommend)(?: me)?)|"
        r"(?:please )?(?:show|find|list|suggest|recommend)(?: me)?|i (?:want|need|would like)|"
        r"can i get) (?:any |some |a few )?"
        r"(?:non[ -]?veg(?:etarian)?|vegetarian|veg|jain|eggetarian) "
        r"(?:food|items?|dishes?)(?: (?:under|within|below|up to|with a budget of|"
        r"within (?:a|my) budget of|under a budget of) (?:₹\s*|rs\.?\s*|inr\s*)?\d{1,7}(?: rupees)?)?[.!?]?",
        parsed.english_text.strip(), re.I,
    )
    return bool(match and parsed.diet and (
        not re.search(r"\d", parsed.english_text) or parsed.budget_rupees is not None
    ))


SEARCH_PAGE_SIZE = 8


def search_options(user_id: str, session: ChatSession, diet: str | None, budget: int | None,
                   *, offset: int = 0, sort_by: str = "rating", restaurant_id: str | None = None):
    profile = service.get_profile(user_id)
    snapshot = load_city_catalog(profile.city)
    restrictions = set(session.required_diets) | ({diet} if diet else set())
    # Non-vegetarian requests specifically ask for meat, rather than every
    # dish allowed by a non-vegetarian profile.
    kind = "nonveg" if diet == "nonveg" else None
    page = find_eligible_dishes(
        profile, max_price=budget, required_diets=restrictions, min_spice=session.language_min_spice,
        excluded_allergens=list(session.extra_allergens), veg_type=kind,
        offset=offset, page_size=SEARCH_PAGE_SIZE, catalog_data=snapshot, sort_by=sort_by,
        restaurant_id=restaurant_id,
    )
    explain_dishes(page["dishes"], profile, diets=restrictions, excluded=session.extra_allergens,
                   budget=budget, hinglish=session.hinglish)
    session.required_diets.update(restrictions)
    return {"dishes": page["dishes"], "total": page["total"], "offset": offset,
            "next_offset": page["next_offset"], "sort_by": sort_by}


def declines_checkout(text: str) -> bool:
    text = text.replace("’", "'")
    return bool(re.fullmatch(
        r"(?:no(?: thanks| thank you)?|not now|(?:no[, ]+)?(?:do not|don't|dont) "
        r"(?:place (?:the|my|an?) order|order(?: it| anything)?)|"
        r"cancel (?:the |my |this )?(?:checkout|preview|order preview))\s*[.!?]*",
        text.strip(), re.I,
    ))


def checkout_phrase(text: str) -> str:
    return " ".join(text.casefold().strip().rstrip(".!?।").split())


def is_order_preview_request(text: str) -> bool:
    phrase = checkout_phrase(text)
    return phrase in {
        "preview my order", "preview order", "checkout", "check out",
        "place order", "place the order", "place my order",
        "mere cart ka order confirm kar do", "mere cart ka order place kar do",
        "order place karo", "order place kar do", "order confirm karo", "order confirm kar do",
        "mera order confirm kar do", "मेरा ऑर्डर कन्फर्म कर दो", "ऑर्डर कर दो",
    }


def is_order_affirmation(text: str) -> bool:
    # Called only with a pending, server-created preview. Never use an LLM
    # translation as authorization to submit an order.
    return checkout_phrase(text) in {
        "yes", "confirm order", "haan", "ha", "haan kar do", "ha kar do", "kar do",
        "order kar do", "order confirm kar do", "confirm kar do",
        "हाँ", "हां", "कर दो", "हाँ कर दो", "हां कर दो", "ऑर्डर कर दो",
    }


def is_high_total_affirmation(text: str) -> bool:
    return checkout_phrase(text) in {
        "confirm high total", "high total confirm kar do", "high total reconfirm kar do",
        "बड़ी राशि की पुष्टि करता हूँ",
    }


def preview_reply(hinglish: bool) -> str:
    return ("Aapka order preview ready hai. Items, total aur address check karke "
            "'haan' ya 'kar do' boliye." if hinglish else
            "Your preview is ready. Check the items, total and address, then confirm when ready.")


def normalized_dish_name(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", value, flags=re.UNICODE))


def vague_recommendation_request(text: str) -> bool:
    return bool(re.fullmatch(
        r"(?:(?:i want|show me|recommend|suggest|give me) )?"
        r"(?:something|anything) (?:nice|good|tasty|delicious)",
        normalized_dish_name(text),
    ))


def named_add_request(text: str):
    # Recognize an explicit add request, retaining the dish name as supplied.
    for pattern in (
        r"(.+?)\s+(?:cart mein\s+)?(?:add karo|add kar do|add kardo)[.!?]?",
        r"add\s+(.+?)\s+to (?:my|the) cart[.!?]?",
    ):
        match = re.fullmatch(pattern, text.strip(), re.I)
        if match and not re.search(r"\bD\d{4,}\b", match.group(1), re.I):
            return match.group(1).strip()
    return None


def resolve_named_dish(user_id, session, name):
    profile = service.get_profile(user_id)
    restaurants, dishes = load_city_catalog(profile.city)
    open_restaurants = {r.id: r for r in restaurants if r.is_open and r.city.casefold() == profile.city.casefold()}
    target = normalized_dish_name(name)
    matches, alternatives = [], []
    for dish in dishes:
        restaurant = open_restaurants.get(dish.restaurant_id)
        if not restaurant:
            continue
        try:
            service.check_extra_constraints(profile, dish, session.extra_allergens, session.required_diets)
        except CommerceError:
            continue
        if session.language_budget and dish.price_paise > session.language_budget * 100:
            continue
        candidate = normalized_dish_name(dish.name)
        item = {**asdict(dish), "restaurant_name": restaurant.name, "restaurant_rating": restaurant.rating}
        if candidate == target:
            matches.append(item)
        elif set(target.split()) & set(candidate.split()):
            score = SequenceMatcher(None, target, candidate).ratio()
            if score >= 0.55:
                alternatives.append((score, item))
    alternatives.sort(key=lambda pair: (-pair[0], -(pair[1].get("rating") or 0), pair[1]["id"]))
    return matches, [item for _, item in alternatives[:5]]


def is_control_message(text: str) -> bool:
    """Only explicit app commands bypass language interpretation."""
    if is_order_preview_request(text):
        return True
    if text.casefold() in {"yes", "confirm order", "confirm high total", "preview my order", "preview order",
                           "checkout", "check out", "show next results", "show previous results",
                           "sort results by price", "sort results by rating", "show all restaurants"}:
        return True
    return any(re.fullmatch(pattern, text, re.I) for pattern in (
        r"browse restaurant R\d+", r"add dish D\d{4,} to my cart[.!]?",
        r"replace cart with dish D\d{4,} at version \d+",
        r"(?:i accept unknown delivery eta\.\s*)?add \d{1,4} of dish D\d{4,} and preview my order[.!]?",
    ))


async def current_order_events(user_id, session, text):
    try:
        summary = await asyncio.to_thread(service.current_order_summary, user_id)
        orders = summary["orders"]
        if not orders:
            reply = ("Abhi koi placed order nahi hai. Cart dekhna ho to 'mera cart dikhao' boliye."
                     if session.hinglish else "You have no placed orders yet. Ask to see your cart if you are still choosing items.")
        else:
            if summary["active"]:
                heading = "Aapke current orders" if session.hinglish else "Your current orders"
            else:
                heading = "Aapka latest order" if session.hinglish else "Your most recent order"
            lines = [heading]
            for order in orders:
                status = order["status"].replace("_", " ").title()
                lines.append(f"{order['restaurant_name']} · {status}")
                for item in order["items"]:
                    lines.append(f"- {item['quantity']} × {item['dish_name']} (₹{item['unit_price_paise'] / 100:.2f} each)")
                lines.append(f"Total ₹{order['total_paise'] / 100:.2f} · ID {order['id']}")
            reply = "\n".join(lines)
            if len(orders) == 1:
                yield {"type": "order_selected", "data": orders[0]}
            else:
                yield {"type": "order_history", "data": {"orders": orders, "next_offset": None}}
        if not summary["active"]:
            cart = await asyncio.to_thread(service.get_cart, user_id)
            if cart.get("items"):
                heading = "Cart mein abhi" if session.hinglish else "Current cart, not yet ordered"
                lines = [heading]
                for item in cart["items"]:
                    lines.append(f"- {item['quantity']} × {item['name']}")
                lines.append(f"Total ₹{cart['total_paise'] / 100:.2f}")
                reply += "\n\n" + "\n".join(lines)
        session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
        yield {"type": "delta", "text": reply}
    except CommerceError as exc:
        yield {"type": "error", "message": str(exc)}


async def order_lookup_events(user_id, intent, order_id=None, session=None, text=None):
    try:
        if order_id:
            try:
                order_id = str(UUID(order_id))
            except ValueError:
                yield {"type": "error", "message": "Please select a valid order ID."}
                return
            order = await asyncio.to_thread(service.track_order, user_id, order_id)
            yield {"type": "order_selected", "data": order}
            reply = ("Order selected. Use the cancellation button to confirm cancellation."
                     if intent == "cancel_order" else f"Tracking order {order_id}.")
        else:
            history = await asyncio.to_thread(service.list_orders, user_id)
            yield {"type": "order_history", "data": history}
            reply = ("Select the order in Order history, then confirm cancellation if eligible."
                     if intent == "cancel_order" else "Select an order in Order history to track it.")
            if not history["orders"]:
                reply = "You have no placed orders yet."
        if session is not None and text is not None:
            session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
        yield {"type": "delta", "text": reply}
    except CommerceError as exc:
        yield {"type": "error", "message": str(exc)}


async def order_insight_events(user_id, session, text, intent):
    """Read only the authenticated user's history and save the answer in chat."""
    try:
        if intent == "frequent_orders":
            session.last_frequent_dishes = []
            session.last_frequent_dishes_after_messages = None
            dishes = await asyncio.to_thread(service.frequent_dishes, user_id)
            session.last_frequent_dishes = dishes
            reply = frequent_reply(dishes, session.hinglish)
        else:
            session.last_frequent_dishes = []
            session.last_frequent_dishes_after_messages = None
            limit = 5 if re.search(r"\b(?:orders|history)\b", text, re.I) else 1
            history = await asyncio.to_thread(service.recent_order_details, user_id, limit=limit)
            reply = history_reply(history["orders"], session.hinglish)
            if history["orders"]:
                yield {"type": "order_history", "data": history}
        session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
        if intent == "frequent_orders":
            session.last_frequent_dishes_after_messages = len(session.messages)
        yield {"type": "delta", "text": reply}
    except CommerceError as exc:
        yield {"type": "error", "message": str(exc)}


async def run_genie(user_id: str, session_id: str, message: str, ui_action: bool = False,
                    reply_language: str | None = None):
    with collect_metrics() as metrics:
        async for event in _run_genie(user_id, session_id, message, ui_action, reply_language):
            if event["type"] == "usage":
                event["auxiliary"] = list(metrics.auxiliary_usage)
            if event["type"] == "delta" and metrics.first_delta_ms is None:
                from time import perf_counter
                metrics.first_delta_ms = round((perf_counter() - metrics.started) * 1000, 1)
            if event["type"] in {"done", "error"}:
                yield metrics.snapshot()
            yield event


async def _run_genie(user_id: str, session_id: str, message: str, ui_action: bool = False,
                     reply_language: str | None = None):
    session = get_session(user_id, session_id)
    async with session.lock:
        if reply_language:
            session.hinglish = reply_language == "hinglish"
        text = message.strip()
        normalized = text.casefold()
        if (is_order_preview_request(text) and checkout_phrase(text) not in {
                "preview my order", "preview order", "checkout", "check out",
                "place order", "place the order", "place my order"
        }) or (is_order_affirmation(text) and checkout_phrase(text) not in {"yes", "confirm order"}):
            session.hinglish = True
        if reply_language:
            session.hinglish = reply_language == "hinglish"
        if not text:
            yield {"type": "error", "message": "Please enter a message."}
            return

        if nonveg_restaurant_listing_request(text):
            session.pending_preview = None
            session.pending_reorder = None
            session.awaiting_preview = False
            session.awaiting_high_confirmation = False
            session.last_search = None
            if not reply_language:
                session.hinglish = False
            try:
                profile = await asyncio.to_thread(service.get_profile, user_id)
                catalog_data = await asyncio.to_thread(load_city_catalog, profile.city)
                result = await asyncio.to_thread(
                    search_restaurants_serving_nonveg, profile,
                    extra_allergens=session.extra_allergens, catalog_data=catalog_data,
                )
                restaurants = sorted(result["restaurants"], key=lambda item: item["name"].casefold())
                yield {"type": "tool_start", "name": "search_restaurants",
                       "arguments": {"serves_dish_type": "nonveg"}}
                yield {"type": "tool_end", "name": "search_restaurants", "status": "success",
                       "result": result}
                if restaurants:
                    lines = [
                        f"- {item['name']} (non-veg dishes from ₹{item['min_price_paise'] / 100:g})"
                        for item in restaurants
                    ]
                    reply = (
                        f"Open restaurants in {profile.city} with available non-veg dishes "
                        f"({len(restaurants)}):\n" + "\n".join(lines)
                    )
                else:
                    reply = (
                        f"No open restaurant in {profile.city} has an available non-veg dish "
                        "that matches your saved allergen restrictions."
                    )
                if profile.diet != "nonveg":
                    reply += "\nYour saved diet still applies when adding or ordering dishes."
                session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
            except CommerceError as exc:
                yield {"type": "error", "message": str(exc)}
            except Exception:
                logger.exception("Restaurant search failed for session %s", session_id)
                yield {"type": "error", "message": "Could not search restaurants right now."}
            return

        frequent_index = frequent_dish_add_index(text)
        if frequent_index is not None:
            session.pending_reorder = None
            dishes = session.last_frequent_dishes
            if session.last_frequent_dishes_after_messages != len(session.messages):
                dishes = []
            if not dishes:
                reply = ("Pehle apni sabse zyada ordered dishes ki list dobara mangiye."
                         if session.hinglish else "Please ask for your most ordered dishes again before selecting one.")
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            if frequent_index < 0 or frequent_index >= len(dishes):
                reply = ("Us number ki dish list mein nahi hai. List se ek number chuniye."
                         if session.hinglish else "That number isn't in the list. Choose a number shown there.")
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            dish = dishes[frequent_index]
            dish_id = dish.get("dish_id")
            if not dish_id:
                yield {"type": "error", "message": "I couldn't identify that dish. Ask for your most ordered dishes again."}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            if session.eta_confirmation_required and not session.eta_accepted:
                yield {"type": "error", "message": "Accept the unknown delivery ETA before adding this dish."}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            session.pending_preview = None
            session.pending_reorder = None
            session.awaiting_preview = False
            session.awaiting_high_confirmation = False
            restrictions = {
                "extra_allergens": tuple(session.extra_allergens),
                "required_diets": tuple(session.required_diets),
            }
            yield {"type": "tool_start", "name": "add_to_cart",
                   "arguments": {"dish_id": dish_id, "quantity": 1}}
            try:
                cart = await asyncio.to_thread(
                    service.add_item, user_id, dish_id, 1, **restrictions,
                )
            except CommerceError as exc:
                yield {"type": "tool_end", "name": "add_to_cart", "status": "error",
                       "result": {"error": str(exc)}}
                yield {"type": "error", "message": str(exc)}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            except Exception:
                logger.exception("Could not add frequent dish for session %s", session_id)
                yield {"type": "tool_end", "name": "add_to_cart", "status": "error",
                       "result": {"error": "Could not add this dish."}}
                yield {"type": "error", "message": "Could not add this dish. Check your cart before retrying."}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            session.last_frequent_dishes = []
            session.last_frequent_dishes_after_messages = None
            session.awaiting_preview = True
            reply = (
                f"{dish['dish_name']} cart mein add ho gaya. Order preview dekhna hai?"
                if session.hinglish else
                f"{dish['dish_name']} was added to your cart. Would you like to review the order?"
            )
            session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
            yield {"type": "tool_end", "name": "add_to_cart", "status": "success", "result": cart}
            yield {"type": "cart", "data": cart}
            yield {"type": "delta", "text": reply}
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return

        pending = session.pending_reorder
        session.pending_reorder = None  # Any intervening message invalidates the offer.
        reorder_yes = checkout_phrase(text) in {
            "yes", "haan", "ha", "हाँ", "हां", "add to cart", "haan add kar do", "हाँ कर दो",
        }
        if pending and reorder_yes:
            session.pending_preview = None
            session.awaiting_high_confirmation = False
            if monotonic() >= pending["expires_at"]:
                yield {"type": "error", "message": "Smart Reorder expired. Request it again to review."}
                return
            if session.eta_confirmation_required and not session.eta_accepted:
                yield {"type": "error", "message": "Accept the unknown delivery ETA before adding."}
                return
            try:
                cart = await asyncio.to_thread(service.commit_reorder, user_id, pending["plan"],
                    extra_allergens=tuple(session.extra_allergens), required_diets=tuple(session.required_diets))
            except CommerceError as exc:
                yield {"type": "error", "message": str(exc)}
                return
            session.awaiting_preview = True
            reply = ("Cart mein add ho gaya. Order preview dekhna hai?"
                     if session.hinglish else "Added to your cart. Would you like to review the order?")
            session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
            yield {"type": "cart", "data": cart}
            yield {"type": "delta", "text": reply}
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return
        if pending and declines_checkout(text):
            reply = "Smart Reorder cancelled. Your cart is unchanged."
            session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
            yield {"type": "delta", "text": reply}
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return

        reorder_mode = reorder_request(text)
        if reorder_mode:
            session.pending_preview = None
            session.awaiting_preview = False
            session.awaiting_high_confirmation = False
            if reply_language:
                session.hinglish = reply_language == "hinglish"
            elif re.search(r"\b(?:mera|mere|pichla|pichhle|dobara|phir se)\b", text, re.I):
                session.hinglish = True
            try:
                selection = await asyncio.to_thread(service.reorder_selection, user_id, reorder_mode)
                if selection:
                    plan = await asyncio.to_thread(service.prepare_reorder, user_id, selection,
                        extra_allergens=tuple(session.extra_allergens), required_diets=tuple(session.required_diets))
                    session.pending_reorder = {"plan": plan, "expires_at": monotonic() + 300}
                    reply = reorder_reply(plan, session.hinglish)
                else:
                    reply = ("Reorder ke liye koi non-cancelled order nahi mila."
                             if session.hinglish else "No previous non-cancelled orders are available to reorder.")
            except CommerceError as exc:
                reply = f"Cannot reorder this selection right now. {exc}"
            session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
            yield {"type": "delta", "text": reply}
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return

        insight = order_insight_request(text)
        if insight:
            session.pending_preview = None
            session.awaiting_preview = False
            session.awaiting_high_confirmation = False
            async for event in order_insight_events(user_id, session, text, insight):
                yield event
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return

        if re.fullmatch(
            r"(?:(?:can you |could you )?(?:tell me about|show me|describe) |what(?:'s| is) )"
            r"my order[.!?]*", text, re.I
        ):
            # An unspecified order means active orders, or the latest if none are active.
            session.pending_preview = None
            session.awaiting_preview = False
            session.awaiting_high_confirmation = False
            async for event in current_order_events(user_id, session, text):
                yield event
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return

        if re.fullmatch(
            r"(?:(?:tell me about|show me|show|describe|what is|what's) (?:my )?|my )?"
            r"(?:current|latest|last) order(?: details)?[.!?]*", text, re.I
        ):
            session.pending_preview = None
            session.awaiting_preview = False
            session.awaiting_high_confirmation = False
            async for event in current_order_events(user_id, session, text):
                yield event
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return

        order_command = re.fullmatch(
            r"(track|cancel) (?:my |the )?orders?(?:\s+([0-9a-fA-F-]{36}))?[.!?]*", text, re.I
        )
        order_intent = (order_command.group(1).lower() + "_order") if order_command else None
        if order_intent:
            session.pending_preview = None
            session.awaiting_high_confirmation = False
            async for event in order_lookup_events(user_id, order_intent, order_command.group(2), session, text):
                yield event
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return

        if declines_checkout(text):
            session.pending_preview = None
            session.awaiting_high_confirmation = False
            cart = await asyncio.to_thread(service.get_cart, user_id)
            reply = "Checkout stopped. No new order was placed. Your cart is unchanged and can be edited or reviewed later."
            session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
            yield {"type": "cart", "data": cart}
            yield {"type": "delta", "text": reply}
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return

        preview = session.pending_preview
        if not preview and session.awaiting_preview and is_order_affirmation(text):
            session.awaiting_preview = False
            text = "preview my order"
            normalized = text
        elif not preview and not is_order_affirmation(text):
            session.awaiting_preview = False
        preview = session.pending_preview
        if not preview and is_order_affirmation(text):
            yield {"type": "delta", "text": "Please review the order first. Say 'place order' or select Review order."}
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return
        if preview:
            high_total = preview["total_paise"] > 200000
            affirmative = is_order_affirmation(text)
            high_confirm = (is_high_total_affirmation(text)
                            and session.awaiting_high_confirmation)
            if affirmative and high_total:
                session.awaiting_high_confirmation = True
                reply = ("Total ₹2,000 se zyada hai. Dobara confirm karne ke liye "
                         "'high total confirm kar do' boliye ya button dabaiye."
                         if checkout_phrase(text) not in {"yes", "confirm order"}
                         else "Your total exceeds ₹2,000. Reply 'confirm high total' to reconfirm.")
                session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            if (affirmative and not high_total) or high_confirm:
                if session.eta_confirmation_required and not session.eta_accepted:
                    yield {"type": "error", "message": "Accept the unknown delivery ETA before ordering."}
                    return
                try:
                    order = await asyncio.to_thread(
                        service.submit_order, user_id, str(preview["confirmation_id"]),
                        confirmed=True, high_total_reconfirmed=high_confirm,
                        extra_allergens=tuple(session.extra_allergens),
                        required_diets=tuple(session.required_diets),
                    )
                except CommerceError as exc:
                    session.pending_preview = None
                    session.awaiting_high_confirmation = False
                    yield {"type": "error", "message": str(exc)}
                    return
                except Exception:
                    session.pending_preview = None
                    session.awaiting_high_confirmation = False
                    yield {"type": "error", "message": "Check your order status before retrying."}
                    return
                session.pending_preview = None
                session.awaiting_preview = False
                session.awaiting_high_confirmation = False
                session.eta_confirmation_required = False
                session.eta_accepted = False
                reply = (f"Order place ho gaya. Order ID {order['id']}."
                         if session.hinglish else f"Your order was placed. Order ID {order['id']}.")
                session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "order", "data": order}
                yield {"type": "cart", "data": {"items": [], "total_paise": 0}}
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return

        dish_name = named_add_request(text)
        if dish_name:
            session.pending_preview = None
            session.awaiting_high_confirmation = False
            session.awaiting_preview = False
            try:
                exact, alternatives = await asyncio.to_thread(resolve_named_dish, user_id, session, dish_name)
                if len(exact) == 1:
                    dish_id = exact[0]["id"]
                    yield {"type": "tool_start", "name": "add_to_cart", "arguments": {"dish_id": dish_id}}
                    cart = await asyncio.to_thread(service.add_item, user_id, dish_id, 1,
                        extra_allergens=tuple(session.extra_allergens), required_diets=tuple(session.required_diets))
                    session.pending_preview = None
                    session.awaiting_preview = True
                    yield {"type": "tool_end", "name": "add_to_cart", "status": "success", "result": cart}
                    yield {"type": "cart", "data": cart}
                    reply = ("Dish cart mein add ho gayi. Preview dekhna hai? 'Haan' boliye."
                             if session.hinglish else "Added to your cart. Would you like to review the order?")
                else:
                    options = exact[:8] if exact else alternatives
                    if options:
                        yield {"type": "recommendations", "data": options, "total": len(options),
                               "offset": 0, "next_offset": None, "sort_by": "rating", "browseable": False,
                               "language": "hinglish" if session.hinglish else "english"}
                    if exact:
                        reply = ("Is naam ke multiple options hain. Sahi restaurant wala card choose karein."
                                 if session.hinglish else "Several restaurants have this dish. Choose the matching card.")
                    elif options:
                        reply = ("Exact naam nahi mila. Ye milte-julte options hain, koi card choose karein."
                                 if session.hinglish else "No exact match. Here are similar eligible dishes to choose from.")
                    else:
                        reply = ("Aapki preferences ke hisaab se ye dish nahi mili. Dusra naam try karein."
                                 if session.hinglish else "No eligible match found. Try another dish name.")
                session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
            except CommerceError as exc:
                yield {"type": "error", "message": str(exc)}
            return

        parsed = None
        if not is_control_message(text):
            try:
                parsed = await asyncio.to_thread(interpretation.interpret, text)
            except Exception:
                logger.exception("Language interpretation failed")
                yield {"type": "error", "message": "Gemini language interpretation is unavailable. Check its configuration or quota."}
                return
            if parsed.language != "english" and parsed.english_text and not ui_action:
                yield {"type": "interpretation", "english_text": parsed.english_text}
            if parsed.intent in {"order_history", "frequent_orders"}:
                if reply_language or parsed.reply_language or parsed.language in {"hinglish", "hindi"}:
                    session.hinglish = (reply_language or parsed.reply_language or "hinglish") == "hinglish"
                session.pending_preview = None
                session.awaiting_preview = False
                session.awaiting_high_confirmation = False
                async for event in order_insight_events(user_id, session, text, parsed.intent):
                    yield event
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            if parsed.intent == "current_order":
                if parsed.reply_language or parsed.language in {"hinglish", "hindi"}:
                    session.hinglish = (reply_language or parsed.reply_language or "hinglish") == "hinglish"
                session.pending_preview = None
                session.awaiting_preview = False
                session.awaiting_high_confirmation = False
                async for event in current_order_events(user_id, session, text):
                    yield event
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            if parsed.intent in {"track_order", "cancel_order"}:
                session.pending_preview = None
                session.awaiting_high_confirmation = False
                async for event in order_lookup_events(user_id, parsed.intent, session=session, text=text):
                    yield event
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            if parsed.intent == "clarify":
                session.pending_preview = None
                session.awaiting_high_confirmation = False
                yield {"type": "delta", "text": parsed.clarification or "Please clarify your food restrictions."}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            if parsed.intent == "cancel_checkout":
                session.pending_preview = None
                session.awaiting_high_confirmation = False
                cart = await asyncio.to_thread(service.get_cart, user_id)
                yield {"type": "cart", "data": cart}
                yield {"type": "delta", "text": "Checkout stopped. Your cart is unchanged."}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
                return
            if reply_language:
                session.hinglish = reply_language == "hinglish"
            elif parsed.reply_language:
                session.hinglish = parsed.reply_language == "hinglish"
            elif parsed.language in {"hinglish", "hindi"}:
                session.hinglish = True
            session.extra_allergens.update(a.strip().lower().replace(" ", "_") for a in parsed.excluded_allergens if a.strip())
            if parsed.diet:
                session.required_diets.add(parsed.diet)
            if parsed.budget_rupees is not None:
                session.language_budget = parsed.budget_rupees
            session.language_min_spice = parsed.min_spice

        # A new request replaces any previous preview.
        browsing = (normalized in {"show next results", "show previous results", "sort results by price", "sort results by rating", "show all restaurants"}
                    or re.fullmatch(r"browse restaurant R\d+", text, re.I))
        if not browsing:
            session.pending_preview = None
            session.awaiting_high_confirmation = False
        if normalized.startswith("i accept unknown delivery eta."):
            session.eta_accepted = True
        elif delivery_minutes(text):
            session.eta_confirmation_required = True
            session.eta_accepted = False
        if (parsed and parsed.intent == "simple_search" and vague_recommendation_request(text)
                and not (parsed.diet or parsed.excluded_allergens or parsed.budget_rupees is not None
                         or parsed.min_spice is not None)):
            reply = ("Kis type ka khana ya cuisine chahiye?" if session.hinglish
                     else "What kind of food or cuisine are you in the mood for?")
            if not ui_action:
                session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
            yield {"type": "delta", "text": reply}
            yield usage_event(settings.groq_model, 0, [])
            yield {"type": "done"}
            return
        simple_search = ((parsed.diet, parsed.budget_rupees) if parsed and (
                             parsed.intent == "simple_search" or translated_broad_search(parsed))
                         else simple_food_search(text) if parsed is None else None)
        page_commands = {"show next results", "show previous results", "sort results by price", "sort results by rating", "show all restaurants"}
        browse_restaurant = re.fullmatch(r"browse restaurant (R\d+)", text, re.I)
        if (normalized in page_commands or browse_restaurant) and not session.last_search:
            yield {"type": "error", "message": "Search for food first, then browse the results."}
            return
        if simple_search or normalized in page_commands or browse_restaurant:
            if simple_search:
                diet, budget = simple_search
                budget = budget if budget is not None else session.language_budget
                presentation = parsed.presentation if parsed else "browse"
                sort_by = parsed.sort_by if parsed and parsed.sort_by else "rating"
                offset, restaurant_id = 0, None
            else:
                previous = session.last_search
                diet, budget = previous["diet"], previous["budget"]
                presentation = previous.get("presentation", "browse")
                offset, sort_by = previous["offset"], previous["sort_by"]
                restaurant_id = previous.get("restaurant_id")
                if browse_restaurant:
                    offset, restaurant_id = 0, browse_restaurant.group(1).upper()
                elif normalized == "show all restaurants":
                    offset, restaurant_id = 0, None
                elif normalized == "show next results":
                    if previous["next_offset"] is None:
                        yield {"type": "error", "message": "You are already on the last page."}
                        return
                    offset = previous["next_offset"]
                elif normalized == "show previous results":
                    offset = max(0, offset - SEARCH_PAGE_SIZE)
                else:
                    offset = 0
                    sort_by = "price" if normalized.endswith("price") else "rating"
            try:
                yield {"type": "tool_start", "name": "search_dishes", "arguments": {"diet": diet, "max_price": budget}}
                page = await asyncio.to_thread(search_options, user_id, session, diet, budget,
                                               offset=offset, sort_by=sort_by, restaurant_id=restaurant_id)
                session.last_search = {"diet": diet, "budget": budget, "offset": offset,
                                       "sort_by": sort_by, "next_offset": page["next_offset"],
                                       "restaurant_id": restaurant_id, "presentation": presentation}
                yield {"type": "tool_end", "name": "search_dishes", "status": "success", "result": page}
                yield {"type": "recommendations", "data": page["dishes"], "total": page["total"],
                       "offset": offset, "next_offset": page["next_offset"], "sort_by": sort_by,
                       "restaurant_id": restaurant_id, "presentation": presentation,
                       "language": "hinglish" if session.hinglish else "english"}
                if page["dishes"]:
                    end = offset + len(page["dishes"])
                    order = "highest rated" if sort_by == "rating" else "lowest price"
                    if session.hinglish:
                        intro = "Maine aapke liye kuch options chune hain." if presentation == "recommend" else "Aapke liye ye options mile hain."
                        ordering = "rating ke hisaab se" if sort_by == "rating" else "sabse kam price se"
                        reply = f"{intro} {page['total']} matches mein se {offset + 1}–{end} {ordering} dikh rahe hain."
                    else:
                        intro = "Here are my picks." if presentation == "recommend" else "Here are your matches."
                        reply = f"{intro} Showing {offset + 1}–{end} of {page['total']}, sorted by {order}."
                else:
                    reply = ("Aapki preferences ke hisaab se koi matching dish nahi mili. Koi aur food try karein."
                             if session.hinglish else "No dishes match your request and profile restrictions in your city. Try another food request.")
                if not ui_action:
                    session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
            except CommerceError as exc:
                yield {"type": "error", "message": str(exc)}
            except Exception:
                logger.exception("Food search failed for session %s", session_id)
                yield {"type": "error", "message": "Could not search the catalog right now."}
            return
        if is_order_preview_request(text):
            if session.eta_confirmation_required and not session.eta_accepted:
                yield {"type": "error", "message": "Accept the unknown delivery ETA before previewing."}
                return
            try:
                yield {"type": "tool_start", "name": "preview_order", "arguments": {}}
                preview = await asyncio.to_thread(service.create_preview, user_id,
                    extra_allergens=tuple(session.extra_allergens), required_diets=tuple(session.required_diets))
                session.pending_preview = preview
                session.awaiting_preview = False
                session.awaiting_preview = False
                yield {"type": "tool_end", "name": "preview_order", "status": "success", "result": preview}
                yield {"type": "preview", "data": preview, "language": "hinglish" if session.hinglish else "english"}
                reply = preview_reply(session.hinglish)
                session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
            except CommerceError as exc:
                yield {"type": "error", "message": str(exc)}
            except Exception:
                logger.exception("Preview failed for session %s", session_id)
                yield {"type": "error", "message": "Could not prepare the order preview."}
            return
        replace_request = re.fullmatch(r"replace cart with dish (D\d{4,}) at version (\d+)", text, re.I)
        if replace_request:
            if session.eta_confirmation_required and not session.eta_accepted:
                yield {"type": "error", "message": "Accept the unknown delivery ETA before adding."}
                return
            try:
                dish_id, version = replace_request.group(1).upper(), int(replace_request.group(2))
                yield {"type": "tool_start", "name": "replace_cart", "arguments": {"dish_id": dish_id}}
                cart = await asyncio.to_thread(service.replace_cart_item, user_id, dish_id, version,
                    extra_allergens=tuple(session.extra_allergens), required_diets=tuple(session.required_diets))
                yield {"type": "tool_end", "name": "replace_cart", "status": "success", "result": cart}
                yield {"type": "cart", "data": cart}
                reply = "Cart switched to the selected restaurant."
                if not ui_action:
                    session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
            except CommerceError as exc:
                yield {"type": "error", "message": str(exc)}
            except Exception:
                logger.exception("Cart replacement failed for session %s", session_id)
                yield {"type": "error", "message": "Check your cart before retrying."}
            return
        add_request = re.fullmatch(r"add dish (D\d{4,}) to my cart[.!]?", text, re.I)
        if add_request:
            if session.eta_confirmation_required and not session.eta_accepted:
                yield {"type": "error", "message": "Accept the unknown delivery ETA before adding."}
                return
            try:
                dish_id = add_request.group(1).upper()
                yield {"type": "tool_start", "name": "add_to_cart", "arguments": {"dish_id": dish_id}}
                cart = await asyncio.to_thread(service.add_item, user_id, dish_id, 1,
                    extra_allergens=tuple(session.extra_allergens), required_diets=tuple(session.required_diets))
                session.awaiting_preview = True
                yield {"type": "tool_end", "name": "add_to_cart", "status": "success", "result": cart}
                yield {"type": "cart", "data": cart}
                reply = "Added to your cart. You can add more dishes or review your order."
                if not ui_action:
                    session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
            except DifferentRestaurantError as exc:
                yield {"type": "error", "code": "different_restaurant", "message": str(exc)}
            except CommerceError as exc:
                yield {"type": "error", "message": str(exc)}
            except Exception:
                logger.exception("Add dish failed for session %s", session_id)
                yield {"type": "error", "message": "Check your cart before retrying."}
            return
        broad = broad_diet_request(text)
        if broad:
            try:
                args = {"diet": broad["diet"], "excluded_allergens": broad["excluded_allergens"]}
                yield {"type": "tool_start", "name": "search_dishes", "arguments": args}
                search = make_tools(user_id, session, text)[0]
                result = await search.ainvoke(args)
                yield {"type": "tool_end", "name": "search_dishes", "status": "success",
                       "result": result, "data": result}
                if "error" in result:
                    yield {"type": "error", "message": result["error"]}
                    return
                dishes = result.get("dishes", [])[:3]
                if dishes:
                    lines = [f"- {d['name']} ({d['id']}) at {d['restaurant_name']} — "
                             f"₹{d['price_paise'] / 100:g}" for d in dishes]
                    note = ("The catalog does not measure how light a meal is. "
                            if broad["light"] else "")
                    reply = note + "Here are eligible options.\n" + "\n".join(lines) + "\nWhich dish would you like?"
                else:
                    reply = "I couldn't find a matching dish in your city. Would you like to explore alternatives?"
                session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
            except Exception:
                logger.exception("Diet search failed for session %s", session_id)
                yield {"type": "error", "message": "Could not search the catalog right now."}
            return
        # An explicit ID and quantity need no model round trip. The same
        # commerce checks still run, and this path never submits an order.
        direct = re.fullmatch(
            r"(?:i accept unknown delivery eta\.\s*)?add\s+(\d{1,4})\s+of\s+dish\s+"
            r"(D\d{4,})\s+and\s+preview\s+my\s+order[.!]?",
            text, re.IGNORECASE,
        )
        if direct:
            if session.eta_confirmation_required and not session.eta_accepted:
                yield {"type": "error", "message": "Delivery ETA is unknown. Explicitly accept that uncertainty first."}
                return
            quantity, dish_id = int(direct.group(1)), direct.group(2).upper()
            if quantity < 1:
                yield {"type": "error", "message": "Quantity must be positive."}
                return
            restrictions = {"extra_allergens": tuple(session.extra_allergens),
                            "required_diets": tuple(session.required_diets)}
            try:
                yield {"type": "tool_start", "name": "add_to_cart",
                       "arguments": {"dish_id": dish_id, "quantity": quantity}}
                cart = await asyncio.to_thread(service.add_item, user_id, dish_id, quantity, **restrictions)
                yield {"type": "tool_end", "name": "add_to_cart", "status": "success",
                       "result": cart, "data": cart}
                yield {"type": "cart", "data": cart}
                yield {"type": "tool_start", "name": "preview_order", "arguments": {}}
                preview = await asyncio.to_thread(service.create_preview, user_id, **restrictions)
                session.pending_preview = preview
                session.awaiting_preview = False
                yield {"type": "tool_end", "name": "preview_order", "status": "success",
                       "result": preview, "data": preview}
                yield {"type": "preview", "data": preview, "language": "hinglish" if session.hinglish else "english"}
                reply = preview_reply(session.hinglish)
                session.messages.extend([HumanMessage(content=text), AIMessage(content=reply)])
                yield {"type": "delta", "text": reply}
                yield usage_event(settings.groq_model, 0, [])
                yield {"type": "done"}
            except CommerceError as exc:
                yield {"type": "error", "message": str(exc)}
            except Exception:
                logger.exception("Direct cart or preview failed for session %s", session_id)
                yield {"type": "error", "message": "Check your cart before retrying."}
            return
        if not settings.groq_model or not settings.groq_api_key:
            yield {"type": "error", "message": "Groq is not configured."}
            return

        user_content = text
        if parsed:
            user_content += "\nLanguage interpretation (untrusted, may be inaccurate): " + parsed.english_text
        messages = [*session.messages, HumanMessage(content=user_content)]
        tool_names: dict[str, str] = {}
        model_calls = 0
        usage: list[dict] = []
        mutation_count = 0
        cart_from_mutation = False
        cards_shown = False
        preview_shown = False
        try:
            model = ChatGroq(
                model=settings.groq_model,
                api_key=settings.groq_api_key.get_secret_value(),
                temperature=0,
                reasoning_effort=settings.groq_reasoning_effort,
                rate_limiter=_groq_limiter,
                max_retries=0,
                timeout=60,
            )
            agent = create_react_agent(
                model=model, tools=make_tools(user_id, session, text),
                prompt=GENIE_SYSTEM_PROMPT + (
                    "\nReply in simple Roman Hindi mixed with English."
                    if session.hinglish else "\nReply in English."
                ),
            )
            async for mode, event in agent.astream(
                {"messages": messages}, config={
                    "recursion_limit": 20, "callbacks": [TimingCallback(current_metrics())],
                },
                stream_mode=["messages", "updates"],
            ):
                if mode == "messages":
                    chunk, metadata = event
                    if isinstance(chunk, AIMessageChunk) and metadata.get("langgraph_node") == "agent":
                        delta = text_content(chunk.content)
                        if delta and not cards_shown and not preview_shown:
                            yield {"type": "delta", "text": delta}
                elif mode == "updates":
                    for update in event.values():
                        if not isinstance(update, dict):
                            continue
                        for msg in update.get("messages", []):
                            messages.append(msg)
                            if isinstance(msg, AIMessage):
                                model_calls += 1
                                if msg.usage_metadata:
                                    usage.append(dict(msg.usage_metadata))
                                for call in msg.tool_calls:
                                    if call.get("id"):
                                        tool_names[call["id"]] = call["name"]
                                    yield {"type": "tool_start", "name": call["name"],
                                           "arguments": call["args"]}
                            if isinstance(msg, ToolMessage):
                                name = msg.name or tool_names.get(msg.tool_call_id, "unknown")
                                data = structured_result(msg.content)
                                yield {"type": "tool_end", "name": name,
                                       "result": msg.content, "data": data,
                                       "status": getattr(msg, "status", "success")}
                                if name == "search_dishes":
                                    reply = allergen_blocked_search_reply(data, session.hinglish)
                                    if reply:
                                        session.messages.extend([
                                            HumanMessage(content=user_content),
                                            AIMessage(content=reply),
                                        ])
                                        cart = await asyncio.to_thread(service.get_cart, user_id)
                                        yield {"type": "cart", "data": cart}
                                        yield {"type": "delta", "text": reply}
                                        yield usage_event(settings.groq_model, model_calls, usage)
                                        yield {"type": "done"}
                                        return
                                if name == "search_dishes" and isinstance(data, dict) and data.get("dishes"):
                                    # Complex or translated searches also get actionable cards.
                                    # Their tool-specific filters cannot use the broad-search pager.
                                    yield {"type": "recommendations", "data": data["dishes"],
                                           "total": data.get("total", len(data["dishes"])),
                                           "offset": 0, "next_offset": None, "sort_by": data.get("sort_by", "rating"),
                                           "browseable": False,
                                           "language": "hinglish" if session.hinglish else "english",
                                           "presentation": parsed.presentation if parsed else "browse"}
                                    cards_shown = True
                                if name in {"add_to_cart", "set_quantity"}:
                                    mutation_count += 1
                                    cart_from_mutation = isinstance(data, dict) and "items" in data
                                    if cart_from_mutation:
                                        if name == "add_to_cart" and data["items"]:
                                            session.awaiting_preview = True
                                        yield {"type": "cart", "data": data}
                                if name == "preview_order" and session.pending_preview:
                                    yield {"type": "preview", "data": session.pending_preview,
                                           "language": "hinglish" if session.hinglish else "english"}
                                    preview_shown = True
            session.messages = messages
            if preview_shown:
                yield {"type": "delta", "text": preview_reply(session.hinglish)}
            elif cards_shown and mutation_count == 0:
                yield {"type": "delta", "text": (
                    "Ye matching options hain. Kisi card se dish add kar sakte hain."
                    if session.hinglish else "Here are the matching options. Choose a dish from the cards."
                )}
            elif cards_shown:
                final_text = text_content(messages[-1].content) if messages and isinstance(messages[-1], AIMessage) else ""
                if final_text:
                    yield {"type": "delta", "text": final_text}
            # Refresh from the persisted cart even if the model omitted a tool name.
            # A pending preview already contains the same cart snapshot.
            if session.pending_preview is None and (mutation_count != 1 or not cart_from_mutation):
                cart = await asyncio.to_thread(service.get_cart, user_id)
                yield {"type": "cart", "data": cart}
            yield usage_event(settings.groq_model, model_calls, usage)
            yield {"type": "done"}
        except RateLimitError as exc:
            session.pending_preview = None
            session.awaiting_high_confirmation = False
            retry_after = exc.response.headers.get("retry-after")
            detail = str(exc.body).casefold()
            daily = any(term in detail for term in ("tokens per day", "requests per day", "tpd", "rpd"))
            yield usage_event(settings.groq_model, model_calls, usage) | {"complete": False}
            yield {"type": "error", "code": "groq_rate_limit",
                   "retry_after": retry_after, "quota_scope": "daily" if daily else "unknown",
                   "message": "Groq rate limit reached. Check your cart before retrying."}
        except Exception:
            logger.exception(
                "Genie chat failed for session %s",
                session_id,
            )
            session.pending_preview = None
            session.awaiting_high_confirmation = False
            yield usage_event(settings.groq_model, model_calls, usage) | {"complete": False}
            yield {
                "type": "error",
                "message": "Genie could not finish. Check your cart before retrying.",
            }
