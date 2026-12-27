"""Authenticated contextual dish recommendations."""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException

from app.commerce import service
from app.commerce.catalog import load_city_catalog
from app.commerce.contextual import contextual_dishes, meal_period
from app.commerce.domain import CommerceError
from app.identity import current_user
from app.weather import WeatherUnavailable, current_city_weather

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])
logger = logging.getLogger(__name__)
INDIA_TIMEZONE = timezone(timedelta(hours=5, minutes=30), name="IST")


@router.get("/contextual")
def contextual(user_id: str = Depends(current_user)):
    try:
        profile = service.get_profile(user_id)
        with service.connect() as db:
            row = db.execute(
                "select default_budget_paise from public.profiles where user_id = %s",
                (user_id,),
            ).fetchone()
        if not row:
            raise CommerceError("Profile not found")
        local_now = datetime.now(INDIA_TIMEZONE)
        period = meal_period(local_now.hour)
        try:
            weather = current_city_weather(profile.city)
        except WeatherUnavailable as exc:
            logger.warning("Weather lookup unavailable for city %s: %s", profile.city, exc)
            weather = None
        restaurants, dishes = load_city_catalog(profile.city)
        options = contextual_dishes(
            restaurants, dishes, profile, period, weather,
            budget_paise=row["default_budget_paise"],
        )
        return {
            "city": profile.city,
            "local_time": local_now.strftime("%I:%M %p"),
            "meal_period": period,
            "weather": weather,
            "weather_notice": (
                "Weather is unavailable; these suggestions use local time and your saved food preferences."
                if weather is None else None
            ),
            "attribution": "Weather by Open-Meteo" if weather else None,
            "dishes": options,
        }
    except CommerceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


__all__ = ["router"]
