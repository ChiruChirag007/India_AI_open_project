from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Query

from app.commerce.catalog import (
    dish_from_row, dishes_for_restaurants, read_rows, restaurant_from_row,
)
from app.commerce.domain import Profile, search_restaurants
from app.models.schemas import Diet

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/restaurants")
def restaurants(
    city: str = Query(min_length=1),
    diet: Diet = Diet.NONVEG,
    allergens: list[str] = Query(default=[]),
    cuisine: str | None = None,
    max_price: int | None = Query(default=None, gt=0, description="Rupees"),
    min_rating: float = Query(default=0, ge=0, le=5),
    max_eta: int | None = Query(default=None, gt=0),
    lat: float | None = Query(default=None, ge=-90, le=90),
    lng: float | None = Query(default=None, ge=-180, le=180),
) -> list[dict]:
    if (lat is None) != (lng is None):
        raise HTTPException(422, "Provide both lat and lng")
    restaurant_rows = read_rows("restaurants", city=city)
    restaurant_list = [restaurant_from_row(r) for r in restaurant_rows]
    ids = {r.id for r in restaurant_list}
    dish_list = [dish_from_row(d) for d in dishes_for_restaurants(ids)]
    return search_restaurants(
        restaurant_list, dish_list, Profile(city, diet.value, tuple(allergens)),
        cuisine=cuisine, max_price_paise=max_price * 100 if max_price else None,
        min_rating=min_rating, max_eta=max_eta,
        location=(lat, lng) if lat is not None and lng is not None else None,
    )


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str) -> list[dict]:
    if not read_rows("restaurants", id=restaurant_id):
        raise HTTPException(404, "Restaurant not found")
    return [asdict(dish_from_row(d)) for d in read_rows("dishes", restaurant_id=restaurant_id)]
