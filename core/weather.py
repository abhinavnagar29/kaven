"""The weather now and for the coming days, anywhere, from open-meteo.com: free, and needs no account.
Only the name of the place leaves this machine."""
from __future__ import annotations

import re
from datetime import date

import httpx

PLACES, FORECAST = "https://geocoding-api.open-meteo.com/v1/search", "https://api.open-meteo.com/v1/forecast"
SKY = {0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle",
       55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain",
       67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
       82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail"}
_ASKED = re.compile(r"\b(weather|temperature|forecast|raining|rain|how (hot|cold|warm)|is it (hot|cold|warm|sunny|snowing|foggy)|humidity)\b", re.IGNORECASE)
_PLACE = re.compile(r"\b(?:in|at|for|of|near)\s+([^\W\d_][^\d?!.\n]*)", re.IGNORECASE)
_WHEN = re.compile(r"\b(today|tomorrow|tonight|now|right now|currently|this|next|week|weekend|days?|morning|evening|afternoon|please|city|the|weather|temperature|like|on|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.IGNORECASE)


class WeatherError(ValueError):
    pass


def place_asked(text: str) -> str | None:
    """The place in a question about the weather. "" if he named none, None if it is not such a question."""
    if not _ASKED.search(text) or len(text) > 160 or re.search(r"\b(code|app|api|write|build|model|dataset|cpu|gpu)\b", text, re.IGNORECASE):
        return None
    for match in reversed(list(_PLACE.finditer(text))):
        if place := " ".join(_WHEN.sub(" ", match[1]).split()).strip(" ,'"):
            return place
    words = " ".join(_WHEN.sub(" ", re.sub(r"\b(what'?s?|is|how|tell|me|show|check|give|will|it|there|travo|hey|a|report|whats|forecast|rain|raining)\b", " ", text, flags=re.I)).split()).strip(" ?.!,'")
    return words if words and len(words.split()) <= 3 else ""


async def weather(place: str, client: httpx.AsyncClient | None = None) -> str:
    own = client or httpx.AsyncClient(timeout=15)
    try:
        found = (await own.get(PLACES, params={"name": place, "count": 1})).raise_for_status().json().get("results")
        if not found and "," in place:  # "Jaipur, India"
            found = (await own.get(PLACES, params={"name": place.split(",")[0].strip(), "count": 1})).raise_for_status().json().get("results")
        if not found:
            raise WeatherError(f"I do not know a place called {place}")
        spot = found[0]
        data = (await own.get(FORECAST, params={
            "latitude": spot["latitude"], "longitude": spot["longitude"], "timezone": "auto", "forecast_days": 4,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})).raise_for_status().json()
        now, days = data["current"], data["daily"]
        where = ", ".join(x for x in (spot["name"], spot.get("admin1"), spot.get("country")) if x)
        lines = [f"{where}, {now['time'].replace('T', ' ')} local time: {now['temperature_2m']:.0f}°C, {SKY.get(now['weather_code'], 'unknown sky')}, "
                 f"feels like {now['apparent_temperature']:.0f}°C, humidity {now['relative_humidity_2m']}%, wind {now['wind_speed_10m']:.0f} km/h"]
        for n, day in enumerate(days["time"]):
            name = ("Today", "Tomorrow")[n] if n < 2 else f"{date.fromisoformat(day):%A}"
            rain = days["precipitation_probability_max"][n]
            lines.append(f"{name}: {days['temperature_2m_min'][n]:.0f} to {days['temperature_2m_max'][n]:.0f}°C, {SKY.get(days['weather_code'][n], '?')}"
                         + (f", {rain}% chance of rain" if rain is not None else ""))
        return "\n".join(lines)
    except httpx.HTTPError as exc:
        raise WeatherError(f"the weather service did not answer ({type(exc).__name__})") from exc
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        if isinstance(exc, WeatherError):
            raise
        raise WeatherError("the weather service sent something I could not read") from exc
    finally:
        if client is None:
            await own.aclose()
