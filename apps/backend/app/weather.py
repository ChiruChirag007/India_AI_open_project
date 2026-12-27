"""City-level current weather lookup using Open-Meteo."""

import json
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


CITY_COORDINATES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}


class WeatherUnavailable(RuntimeError):
    """Weather could not be fetched or validated."""


def current_city_weather(city: str) -> dict:
    coordinates = CITY_COORDINATES.get(city)
    if not coordinates:
        raise WeatherUnavailable("Weather coordinates are unavailable for this city")
    query = urlencode({
        "latitude": coordinates[0],
        "longitude": coordinates[1],
        "current": "temperature_2m,precipitation,weather_code",
        "timezone": "Asia/Kolkata",
    })
    request = Request(
        f"https://api.open-meteo.com/v1/forecast?{query}",
        headers={"User-Agent": "TwiggyGenie/1.0"},
    )
    try:
        with urlopen(request, timeout=4) as response:
            data = json.load(response)
    except (OSError, URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise WeatherUnavailable("Open-Meteo is unavailable") from exc
    current = data.get("current") if isinstance(data, dict) else None
    if not isinstance(current, dict):
        raise WeatherUnavailable("Open-Meteo returned an invalid response")
    temperature = current.get("temperature_2m")
    precipitation = current.get("precipitation")
    code = current.get("weather_code")
    if (
        isinstance(temperature, bool) or not isinstance(temperature, (int, float))
        or isinstance(precipitation, bool) or not isinstance(precipitation, (int, float))
        or isinstance(code, bool) or not isinstance(code, int)
    ):
        raise WeatherUnavailable("Open-Meteo returned incomplete weather data")
    if not -80 <= temperature <= 65 or not 0 <= precipitation <= 1000 or not 0 <= code <= 99:
        raise WeatherUnavailable("Open-Meteo returned out-of-range weather data")
    if code in {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99} or precipitation > 0:
        condition = "rainy"
    elif temperature >= 32:
        condition = "hot"
    elif temperature <= 18:
        condition = "cold"
    elif code in {1, 2, 3, 45, 48}:
        condition = "cloudy"
    else:
        condition = "clear"
    return {
        "temperature_c": round(float(temperature), 1),
        "precipitation_mm": round(float(precipitation), 1),
        "condition": condition,
    }
