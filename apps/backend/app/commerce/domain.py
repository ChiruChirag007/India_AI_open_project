"""Commerce rules. Persistence and HTTP integration are separate concerns."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from math import asin, cos, radians, sin, sqrt
from uuid import uuid4


class CommerceError(ValueError):
    """A requested operation violates a commerce rule."""


class DifferentRestaurantError(CommerceError):
    """The selected dish belongs to a different restaurant from the cart."""


def normalize_diet_label(value: str) -> str:
    """Map known labels to the four supported diets without relaxing restrictions."""
    key = " ".join(value.strip().casefold().replace("-", " ").replace("_", " ").split())
    aliases = {
        "veg": "veg", "vegetarian": "veg",
        "jain": "jain", "jain vegetarian": "jain",
        "eggetarian": "eggetarian", "eggitarian": "eggetarian",
        "ovo vegetarian": "eggetarian",
        "nonveg": "nonveg", "non veg": "nonveg", "non vegetarian": "nonveg",
        "nonvegetarian": "nonveg",
    }
    if key not in aliases:
        raise CommerceError("Unsupported diet label. Use veg, jain, eggetarian or nonveg.")
    return aliases[key]


@dataclass(frozen=True)
class Profile:
    city: str
    diet: str
    allergens: tuple[str, ...] = ()


@dataclass(frozen=True)
class Restaurant:
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    lat: float | None = None
    lng: float | None = None


@dataclass(frozen=True)
class Dish:
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    allergens: tuple[str, ...] | None
    price_paise: int
    prep_minutes: int
    available: bool = True
    spice_level: int | None = None
    rating: float | None = None


def normalize_allergen(value: str) -> str:
    value = value.strip().lower().replace(" ", "_")
    return {"peanuts": "peanut", "tree_nuts": "tree_nut"}.get(value, value)


def check_dish(profile: Profile, dish: Dish) -> None:
    allowed = {
        "veg": {"veg"},
        "jain": {"veg"},
        "eggetarian": {"veg", "egg"},
        "nonveg": {"veg", "egg", "nonveg"},
    }
    if profile.diet not in allowed or dish.veg_type not in allowed[profile.diet]:
        raise CommerceError("Dish does not match the user's diet")
    if profile.diet == "jain" and not dish.jain_friendly:
        raise CommerceError("Dish is not marked Jain-friendly")
    excluded = {normalize_allergen(a) for a in profile.allergens}
    if excluded and dish.allergens is None:
        raise CommerceError("Dish allergen information is unknown")
    if excluded.intersection(normalize_allergen(a) for a in (dish.allergens or ())):
        raise CommerceError("Dish contains an excluded allergen")
    if not dish.available:
        raise CommerceError("Dish is unavailable")
    if dish.price_paise < 0 or dish.prep_minutes < 0:
        raise CommerceError("Invalid dish price or preparation time")


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    """Estimate travel at 20 km/h, with a minimum of one minute using Harversine formula."""
    from math import ceil

    a = sin(radians(lat2 - lat1) / 2) ** 2 + (
        cos(radians(lat1)) * cos(radians(lat2))
        * sin(radians(lng2 - lng1) / 2) ** 2
    )
    distance_km = 6371 * 2 * asin(min(1.0, sqrt(a)))
    return max(1, ceil(distance_km / 20 * 60))


def search_restaurants(
    restaurants: list[Restaurant], dishes: list[Dish], profile: Profile,
    *, cuisine: str | None = None, max_price_paise: int | None = None,
    min_rating: float = 0, max_eta: int | None = None,
    location: tuple[float, float] | None = None,
) -> list[dict]:
    results = []
    by_restaurant: dict[str, list[Dish]] = {}
    for dish in dishes:
        by_restaurant.setdefault(dish.restaurant_id, []).append(dish)
    for restaurant in restaurants:
        if restaurant.city.casefold() != profile.city.casefold():
            continue
        if cuisine and restaurant.cuisine.casefold() != cuisine.casefold():
            continue
        if restaurant.rating < min_rating:
            continue
        eligible = []
        for dish in by_restaurant.get(restaurant.id, []):
            try:
                check_dish(profile, dish)
            except CommerceError:
                continue
            if max_price_paise is not None and dish.price_paise > max_price_paise:
                continue
            eta = None
            if location and restaurant.lat is not None and restaurant.lng is not None:
                eta = dish.prep_minutes + travel_minutes(
                    restaurant.lat, restaurant.lng, *location
                )
            if max_eta is not None and (eta is None or eta > max_eta):
                continue
            eligible.append((dish, eta))
        if eligible:
            etas = [eta for _, eta in eligible if eta is not None]
            results.append({
                "restaurant_id": restaurant.id, "name": restaurant.name,
                "is_open": restaurant.is_open,
                "min_price_paise": min(d.price_paise for d, _ in eligible),
                "eta_minutes": min(etas) if etas else None,
            })
    return results


@dataclass
class Cart:
    restaurant_id: str | None = None
    items: dict[str, int] = field(default_factory=dict)
    version: int = 1


def add_to_cart(
    cart: Cart, profile: Profile, restaurant: Restaurant, dish: Dish, quantity: int,
) -> None:
    if quantity < 1:
        raise CommerceError("Quantity must be positive")
    if not restaurant.is_open or restaurant.city.casefold() != profile.city.casefold():
        raise CommerceError("Restaurant is closed or outside the user's city")
    if dish.restaurant_id != restaurant.id:
        raise CommerceError("Dish does not belong to restaurant")
    if cart.restaurant_id not in (None, restaurant.id):
        raise DifferentRestaurantError("This dish is from a different restaurant. Review your cart before switching.")
    check_dish(profile, dish)
    cart.restaurant_id = restaurant.id
    cart.items[dish.id] = cart.items.get(dish.id, 0) + quantity
    cart.version += 1


def view_cart(cart: Cart, menu: dict[str, Dish]) -> dict:
    lines = []
    for dish_id, quantity in cart.items.items():
        if dish_id not in menu:
            raise CommerceError("Cart contains a missing dish")
        dish = menu[dish_id]
        lines.append({
            "dish_id": dish_id, "name": dish.name, "quantity": quantity,
            "unit_price_paise": dish.price_paise,
            "subtotal_paise": dish.price_paise * quantity,
        })
    return {"items": lines, "total_paise": sum(x["subtotal_paise"] for x in lines)}


@dataclass
class Preview:
    confirmation_id: str
    cart_version: int
    total_paise: int
    expires_at: datetime
    consumed: bool = False


def preview_order(cart: Cart, menu: dict[str, Dish], now: datetime) -> tuple[Preview, dict]:
    summary = view_cart(cart, menu)
    if not summary["items"]:
        raise CommerceError("Cart is empty")
    preview = Preview(
        str(uuid4()), cart.version, summary["total_paise"], now + timedelta(minutes=5)
    )
    return preview, summary


def place_order(
    cart: Cart, profile: Profile, restaurant: Restaurant, menu: dict[str, Dish],
    preview: Preview | None, confirmation_id: str, now: datetime,
    *, confirmed: bool = False, high_total_reconfirmed: bool = False,
) -> dict:
    if not preview or preview.confirmation_id != confirmation_id:
        raise CommerceError("A valid preview is required")
    if preview.consumed or now >= preview.expires_at:
        raise CommerceError("Preview has expired or was already used")
    if preview.cart_version != cart.version or not cart.items:
        raise CommerceError("Cart changed; preview again")
    if not confirmed:
        raise CommerceError("User confirmation is required")
    if not restaurant.is_open or restaurant.id != cart.restaurant_id:
        raise CommerceError("Restaurant is unavailable")
    if restaurant.city.casefold() != profile.city.casefold():
        raise CommerceError("Restaurant is outside the user's city")
    for dish_id in cart.items:
        if dish_id not in menu or menu[dish_id].restaurant_id != restaurant.id:
            raise CommerceError("Invalid cart dish")
        check_dish(profile, menu[dish_id])
    summary = view_cart(cart, menu)
    if summary["total_paise"] != preview.total_paise:
        raise CommerceError("Price changed; preview again")
    if summary["total_paise"] > 200000 and not high_total_reconfirmed:
        raise CommerceError("Total exceeds ₹2,000; reconfirm the amount")
    preview.consumed = True
    order = {
        "id": str(uuid4()), "restaurant_id": restaurant.id,
        "status": "PLACED", "created_at": now, **summary,
    }
    cart.items.clear()
    cart.restaurant_id = None
    cart.version += 1
    return order


ORDER_STAGES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")


def simulated_status(created_at: datetime, now: datetime, cancelled: bool = False) -> str:
    if cancelled:
        return "CANCELLED"
    elapsed = max(0, (now - created_at).total_seconds())
    return ORDER_STAGES[min(int(elapsed // 30), len(ORDER_STAGES) - 1)]


def can_cancel(status: str) -> bool:
    return status in ("PLACED", "ACCEPTED")
