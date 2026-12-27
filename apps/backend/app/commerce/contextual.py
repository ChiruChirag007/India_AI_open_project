"""Time- and weather-aware ranking over the existing safe catalog."""

from app.commerce.domain import CommerceError, Profile, check_dish

MEAL_TERMS = {
    "breakfast": ("idli", "dosa", "poha", "upma", "paratha", "omelette", "uttapam", "toast"),
    "lunch": ("thali", "rice", "meal", "dal", "curry", "roti", "biryani"),
    "evening": ("chaat", "samosa", "pakora", "roll", "sandwich", "momo", "snack"),
    "dinner": ("thali", "rice", "dal", "curry", "roti", "biryani", "paneer"),
    "late night": ("roll", "noodle", "sandwich", "pizza", "burger", "biryani"),
}
WEATHER_TERMS = {
    "rainy": ("soup", "chai", "tea", "pakora", "pakoda", "bhaji"),
    "hot": ("lassi", "juice", "salad", "raita", "curd", "kulfi"),
    "cold": ("soup", "chai", "tea", "coffee", "stew"),
}


def meal_period(hour: int) -> str:
    if 5 <= hour < 11:
        return "breakfast"
    if 11 <= hour < 16:
        return "lunch"
    if 16 <= hour < 19:
        return "evening"
    if 19 <= hour < 23:
        return "dinner"
    return "late night"


def contextual_dishes(restaurants, dishes, profile: Profile, period: str, weather: dict | None,
                      *, budget_paise: int, limit: int = 6) -> list[dict]:
    open_restaurants = {
        restaurant.id: restaurant for restaurant in restaurants
        if restaurant.is_open and restaurant.city.casefold() == profile.city.casefold()
    }
    ranked = []
    for dish in dishes:
        restaurant = open_restaurants.get(dish.restaurant_id)
        if not restaurant or dish.price_paise > budget_paise:
            continue
        try:
            check_dish(profile, dish)
        except CommerceError:
            continue
        name = dish.name.casefold()
        reasons = []
        score = 0
        if any(term in name for term in MEAL_TERMS[period]):
            score += 3
            reasons.append(f"Often enjoyed for {period}")
        condition = weather.get("condition") if weather else None
        if condition in WEATHER_TERMS and any(term in name for term in WEATHER_TERMS[condition]):
            score += 2
            reasons.append(f"A weather-aware pick for {condition} conditions")
        if not reasons:
            reasons.append("Matches your saved food preferences")
        ranked.append((score, dish.rating or 0, restaurant.rating, dish.id, {
            "id": dish.id, "name": dish.name, "restaurant_id": restaurant.id,
            "restaurant_name": restaurant.name, "price_paise": dish.price_paise,
            "prep_minutes": dish.prep_minutes, "veg_type": dish.veg_type,
            "rating": dish.rating, "allergens": dish.allergens,
            "jain_friendly": dish.jain_friendly, "spice_level": dish.spice_level,
            "why_recommended": reasons,
        }))
    ranked.sort(key=lambda result: (-result[0], -result[1], -result[2], result[3]))
    return [result[4] for result in ranked[:limit]]
