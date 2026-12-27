"""Read the menu catalog from the existing Supabase project."""

from dataclasses import asdict, replace
from collections import Counter
import re

from app.commerce.domain import (
    CommerceError, Dish, Profile, Restaurant, check_dish, normalize_allergen, normalize_diet_label,
    search_restaurants, travel_minutes,
)
from app.config import settings
from app.telemetry import measure_io


CATALOG_COLUMNS = {
    "restaurants": "id,name,city,cuisine,rating,is_open,lat,lng",
    "dishes": "id,restaurant_id,name,veg_type,jain_friendly,allergens,price_paise,"
              "prep_minutes,available,spice_level,rating",
}


def read_rows(table: str, *, in_filters=None, **filters: str) -> list[dict]:
    from supabase import create_client

    if not settings.supabase_url or not settings.supabase_anon_key:
        raise RuntimeError("Supabase catalog configuration is missing")
    client = create_client(
        settings.supabase_url, settings.supabase_anon_key.get_secret_value()
    )
    rows = []
    offset = 0
    total = None
    while True:
        query = client.table(table).select(
            CATALOG_COLUMNS.get(table, "*"), count="exact" if offset == 0 else None
        ).order("id")
        for key, value in filters.items():
            query = query.eq(key, value)
        for key, values in (in_filters or {}).items():
            query = query.in_(key, values)
        with measure_io("catalog"):
            response = query.range(offset, offset + 499).execute()
        batch = response.data
        if offset == 0:
            total = response.count
        if not batch:
            break
        rows.extend(batch)
        # A deployed PostgREST instance may cap rows below the requested size.
        offset += len(batch)
        if total is not None and offset >= total:
            break
    return rows


def dishes_for_restaurants(restaurant_ids) -> list[dict]:
    # Bound URL length for PostgREST while retaining every matching row.
    ids = sorted(set(restaurant_ids))
    rows = []
    for start in range(0, len(ids), 100):
        rows.extend(read_rows("dishes", in_filters={"restaurant_id": ids[start:start + 100]}))
    return rows


def restaurant_from_row(row: dict) -> Restaurant:
    return Restaurant(**{key: row[key] for key in (
        "id", "name", "city", "cuisine", "rating", "is_open", "lat", "lng"
    )})


def dish_from_row(row: dict) -> Dish:
    values = {key: row[key] for key in (
        "id", "restaurant_id", "name", "veg_type", "jain_friendly",
        "price_paise", "prep_minutes", "available", "spice_level", "rating"
    )}
    values["allergens"] = (
        None if row.get("allergens") is None else tuple(row["allergens"])
    )
    return Dish(**values)


def load_city_catalog(city: str) -> tuple[list[Restaurant], list[Dish]]:
    """Load one read-only city snapshot for a single Genie turn."""
    restaurants = [restaurant_from_row(row) for row in read_rows("restaurants", city=city)]
    dishes = [dish_from_row(row) for row in dishes_for_restaurants(r.id for r in restaurants)]
    return restaurants, dishes


def search_for_profile(
    profile: Profile, *, cuisine: str | None = None,
    max_price: int | None = None, min_rating: float = 0,
    max_eta: int | None = None, lat: float | None = None,
    lng: float | None = None, catalog_data=None,
) -> dict:
    """Search open restaurants. max_price is a dish price in rupees."""
    if (lat is None) != (lng is None):
        raise CommerceError("Provide both lat and lng.")
    if max_price is not None and max_price <= 0:
        raise CommerceError("Maximum price must be positive.")
    restaurants, dishes = catalog_data if catalog_data is not None else load_city_catalog(profile.city)
    results = search_restaurants(
        restaurants, dishes, profile, cuisine=cuisine,
        max_price_paise=max_price * 100 if max_price is not None else None,
        min_rating=min_rating, max_eta=max_eta,
        location=(lat, lng) if lat is not None and lng is not None else None,
    )
    return {"restaurants": [r for r in results if r["is_open"]]}


def search_restaurants_serving_nonveg(
    profile: Profile, *, extra_allergens=(), cuisine: str | None = None,
    max_price: int | None = None, min_rating: float = 0, catalog_data=None,
) -> dict:
    """List venues with safe, available non-veg dishes without changing order rules."""
    if max_price is not None and max_price <= 0:
        raise CommerceError("Maximum price must be positive.")
    restaurants, dishes = catalog_data if catalog_data is not None else load_city_catalog(profile.city)
    discovery_profile = replace(
        profile,
        diet="nonveg",
        allergens=tuple({*profile.allergens, *extra_allergens}),
    )
    nonveg_dishes = [dish for dish in dishes if dish.veg_type == "nonveg"]
    results = search_restaurants(
        restaurants, nonveg_dishes, discovery_profile, cuisine=cuisine,
        max_price_paise=max_price * 100 if max_price is not None else None,
        min_rating=min_rating,
    )
    return {"restaurants": [restaurant for restaurant in results if restaurant["is_open"]]}


def search_terms(query, cuisine, excluded_allergens):
    """Separate known dietary labels from literal dish-name searches."""
    query = (query or "").strip().casefold()
    cuisine = (cuisine or "").strip().casefold() or None
    excluded = list(excluded_allergens)
    diets = set()
    for label, diet in (("vegetarian", "veg"), ("jain", "jain"), ("eggetarian", "eggetarian")):
        if re.search(r"\b" + label + r"\b", query + " " + (cuisine or "")):
            diets.add(diet)
    for label, allergen in (("gluten free", "gluten"), ("dairy free", "dairy"),
                            ("peanut free", "peanut"), ("soy free", "soy")):
        pattern = r"\b" + label.replace(" ", r"[ -]+") + r"\b"
        if re.search(pattern, query):
            excluded.append(allergen)
            query = re.sub(pattern, " ", query)
    for allergen in ("gluten", "dairy", "peanut", "soy", "egg", "shellfish"):
        pattern = r"\b(?:without|no|free of)\s+" + allergen + r"s?\b"
        if re.search(pattern, query):
            excluded.append(allergen)
            query = re.sub(pattern, " ", query)
    query = re.sub(r"\b(vegetarian|jain|eggetarian|nonveg|non-veg|food|lunch|dinner|light)\b",
                   " ", query)
    query = " ".join(query.split())
    query = re.sub(r"\bbiryanis\b", "biryani", query)
    if query in {"dessert", "desserts"}:
        cuisine, query = "desserts", ""
    if cuisine == "vegetarian" or cuisine == "jain":
        cuisine = None
    # Restaurant categories use North Indian and South Indian.
    cuisines = {"indian": {"north indian", "south indian"}}.get(cuisine, {cuisine}) if cuisine else None
    return query or None, cuisines, excluded, diets


def find_eligible_dishes(
    profile: Profile, *, query: str | None = None, cuisine: str | None = None,
    max_price: int | None = None, min_spice: int | None = None,
    quantity: int = 1, max_total: int | None = None,
    excluded_allergens: list[str] | None = None, max_prep_minutes: int | None = None,
    diet: str | None = None,
    required_diets=(),
    veg_type: str | None = None,
    sort_by: str = "price",
    restaurant_id: str | None = None,
    max_eta: int | None = None, lat: float | None = None, lng: float | None = None,
    offset: int = 0, page_size: int = 12, catalog_data=None,
) -> dict:
    """Genie-only paginated discovery. Final cart checks remain authoritative."""
    if (max_price is not None and max_price <= 0) or not 0 <= offset or not 1 <= page_size <= 50:
        raise CommerceError("Invalid search bounds.")
    if min_spice is not None and not 0 <= min_spice <= 5:
        raise CommerceError("Spice level must be between 0 and 5.")
    if quantity < 1 or (max_total is not None and max_total <= 0):
        raise CommerceError("Quantity and total budget must be positive.")
    if (lat is None) != (lng is None):
        raise CommerceError("Provide both lat and lng.")
    if max_eta is not None and max_eta <= 0:
        raise CommerceError("ETA limit must be positive.")
    if max_prep_minutes is not None and max_prep_minutes <= 0:
        raise CommerceError("Preparation time limit must be positive.")
    if lat is not None and not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise CommerceError("Invalid delivery coordinates.")
    query, cuisines, extra, diets = search_terms(query, cuisine, excluded_allergens or [])
    if diet:
        diets.add(normalize_diet_label(diet))
    diets = {normalize_diet_label(label) for label in diets}
    diets.update(required_diets)
    if not diets <= {"veg", "jain", "eggetarian", "nonveg"}:
        raise CommerceError("Unknown diet.")
    if veg_type is not None and veg_type not in {"veg", "egg", "nonveg"}:
        raise CommerceError("Unknown dish type.")
    if sort_by not in {"price", "rating"}:
        raise CommerceError("Unknown sort order.")
    search_profile = replace(profile, allergens=tuple(
        sorted({normalize_allergen(a) for a in (*profile.allergens, *extra)})
    ))
    all_restaurants, dishes = (
        catalog_data if catalog_data is not None else load_city_catalog(profile.city)
    )
    restaurants = {
        r.id: r for r in all_restaurants
        if r.is_open and (restaurant_id is None or r.id == restaurant_id)
        and (cuisines is None or r.cuisine.casefold() in cuisines)
    }
    matches = []
    blocked = Counter()
    for dish in dishes:
        if veg_type is not None and dish.veg_type != veg_type:
            continue
        if dish.restaurant_id not in restaurants:
            continue
        if query and query not in dish.name.casefold():
            continue
        if max_price is not None and dish.price_paise > max_price * 100:
            continue
        if max_total is not None and dish.price_paise * quantity > max_total * 100:
            continue
        if min_spice is not None and (dish.spice_level is None or dish.spice_level < min_spice):
            continue
        if max_prep_minutes is not None and dish.prep_minutes > max_prep_minutes:
            continue
        restaurant = restaurants[dish.restaurant_id]
        eta = None
        if lat is not None and restaurant.lat is not None and restaurant.lng is not None:
            eta = dish.prep_minutes + travel_minutes(restaurant.lat, restaurant.lng, lat, lng)
        if max_eta is not None and lat is not None and eta is None:
            continue
        if max_eta is not None and eta is not None and eta > max_eta:
            continue
        try:
            check_dish(search_profile, dish)
            for requested_diet in diets:
                check_dish(replace(search_profile, diet=requested_diet), dish)
        except CommerceError as exc:
            blocked[str(exc)] += 1
            continue
        matches.append({**asdict(dish), "restaurant_name": restaurant.name,
                        "restaurant_rating": restaurant.rating,
                        "quantity": quantity, "total_paise": dish.price_paise * quantity,
                        "eta_minutes": eta})
    if sort_by == "rating":
        matches.sort(key=lambda d: (
            d["rating"] is None, -(d["rating"] or 0), -d["restaurant_rating"],
            d["price_paise"], d["id"],
        ))
    else:
        matches.sort(key=lambda d: (d["price_paise"], d["id"]))
    end = offset + page_size
    return {"dishes": matches[offset:end], "total": len(matches), "blocked_count": sum(blocked.values()),
            "blocked_reasons": dict(blocked),
            "eta_unverified": max_eta is not None and lat is None,
            "next_offset": end if end < len(matches) else None}


def get_restaurant_menu(restaurant_id: str) -> dict:
    if not read_rows("restaurants", id=restaurant_id):
        raise CommerceError("Restaurant not found.")
    return {
        "restaurant_id": restaurant_id,
        "dishes": [
            asdict(dish_from_row(row))
            for row in read_rows("dishes", restaurant_id=restaurant_id)
        ],
    }
