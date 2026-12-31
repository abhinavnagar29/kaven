"""Plan a whole trip (ADR 047): days, sights, food, a place to stay, the way there, weather and money.

Code makes the plan, from what the map services say. The model is not asked to: a 4B model fills a gap in its
knowledge with a temple that does not exist. It only reads web pages for what maps do not know, which is fees,
closed days and fares, and there core/research checks its numbers and names its sources.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from urllib.parse import urlencode

import httpx

from core import travel
from core.weather import FORECAST, SKY

SIGHTS_A_DAY, MAX_DAYS = 4, 10
_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)} | {"a": 1}
_N = r"(\d{1,2}|" + "|".join(_NUMBERS) + ")"
_TRIP = re.compile(r"\b(trip|itinerary|tour|vacation|holidays?|getaway|travel plan)\b", re.I)
_ASKS = re.compile(rf"\b(plan|make|create|suggest|give|want|need|help|itinerary|going)\b|^\W*trip to\b|\b{_N}[\s-]*(day|night)s?\b|\bweekend\b", re.I)
_NOT = re.compile(r"\b(code|app|website|api|database|project|business|round trip time|guitar|tour of (the|this) code|cancel|booked|email|remind|deadline)\b", re.I)
_DAYS = re.compile(rf"\b(?:for\s+|of\s+)?{_N}[\s-]*(day|night)s?\b(?:\s+(?:and\s+)?{_N}[\s-]*nights?\b)?", re.I)
_WEEKEND = re.compile(r"\b(?:for\s+|on\s+)?(?:the\s+|a\s+|this\s+|next\s+)?weekend\b", re.I)
_BUDGET = re.compile(r"\b(?:(?:with\s+)?(?:in\s+)?(?:a\s+|my\s+)?(?:total\s+)?budget(?:\s+(?:of|is|to))?|under|within|below|less than|up ?to|around)\s*(?:rs\.?|₹|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|lakhs?|l)?\b(?:\s*(?:rs|rupees|inr))?(\s*(?:per|each|a) (?:person|head))?", re.I)
_PEOPLE = re.compile(rf"\b(?:for|with|of|we are)?\s*(?:my\s+)?{_N}\s+(people|persons?|adults|members|travell?ers|friends|of us)\b", re.I)
_COUPLE = re.compile(r"\b(?:for\s+(?:a\s+)?couple|with\s+my\s+(?:wife|husband|girlfriend|boyfriend|partner|friend))\b", re.I)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DATE = re.compile(r"\b(?:on|from|starting(?: on| from)?)?\s*(?:(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?)\b", re.I)
_SOON = re.compile(r"\b(?:from\s+)?(today|tomorrow)\b", re.I)
_NAME = r"[^\W\d_][^\d?!.;:]*?"
_END = r"(?=\s+(?:to|for|from|under|within|with|on|in|and|by|starting|next|this|please)\b|[,?!.;]|\s*$)"
_FROM = re.compile(rf"\bfrom\s+({_NAME}){_END}", re.I)
_TO = re.compile(rf"\b(?:to|for|in|of|visit|around|explore)\s+(?!me\b|my\b|us\b|a\b|the\b\s*$)({_NAME}){_END}", re.I)
_BEFORE = re.compile(rf"({_NAME})\s+(?:trip|itinerary|tour|vacation|holidays?|getaway)\b", re.I)
_FILLER = re.compile(r"\b(plan|make|create|suggest|give|me|a|an|my|the|please|want|need|i|we|to|go|on|for|can|you|help|with|short|long|budget|cheap|solo|family|complete|full|detailed|travel|road|day|days|good|best|nice|us|our|what|is|how|about|travo|hey|next|this)\b", re.I)


@dataclass(frozen=True)
class Trip:
    to: str
    start: str = ""
    days: int = 2
    budget: int | None = None  # for everyone together
    people: int = 1
    when: date | None = None


def _number(text: str) -> int:
    return _NUMBERS.get(text.lower()) or int(text)


def _details(text: str, today: date) -> tuple[dict, str]:
    """What he said about days, money, people and dates, and the text without it."""
    out: dict = {}

    def cut(pattern: re.Pattern, use) -> None:  # noqa: ANN001
        nonlocal text
        if match := pattern.search(text):
            if use(match) is not False:
                text = f"{text[:match.start()]} , {text[match.end():]}" if match.end() < len(text) else text[:match.start()]

    def money(m: re.Match) -> None:
        value = float(m[1].replace(",", "")) * {"k": 1e3, "t": 1e3, "l": 1e5}.get((m[2] or " ")[0].lower(), 1)
        out["budget"], out["each"] = int(value), bool(m[3])

    def day(m: re.Match) -> bool | None:
        month = _MONTHS.index((m[2] or m[3])[:3].lower()) + 1
        try:
            when = date(today.year, month, int(m[1] or m[4]))
            out["when"] = when if when >= today else date(today.year + 1, month, when.day)
        except ValueError:
            return False
        return None
    cut(_BUDGET, money)
    cut(_PEOPLE, lambda m: out.update(people=_number(m[1]) + (m[2].lower() == "friends" and "with" in m[0].lower())))
    cut(_COUPLE, lambda m: out.update(people=2))
    cut(_DATE, day)
    cut(_SOON, lambda m: out.update(when=today + timedelta(m[1].lower() == "tomorrow")))
    cut(_DAYS, lambda m: out.update(days=_number(m[1]) + (m[2].lower() == "night")))

    def weekend(m: re.Match) -> None:
        out.setdefault("days", 2)
        out.setdefault("when", today + timedelta((5 - today.weekday()) % 7 + 7 * ("next" in m[0].lower())))
    cut(_WEEKEND, weekend)
    if out.pop("each", False):
        out["budget"] *= out.get("people", 1)
    if "days" in out:
        out["days"] = max(1, min(MAX_DAYS, out["days"]))
    return out, text


def understand(text: str, today: date | None = None) -> Trip | None:
    """"plan a 3 day trip to Hampi from Bangalore under 15k for 2 people" -> Trip. None if it is something else."""
    if len(text) > 300 or not _TRIP.search(text) or not _ASKS.search(text) or _NOT.search(text):
        return None
    details, rest = _details(text, today or date.today())
    start = ""
    if match := _FROM.search(rest):
        start, rest = match[1].strip(" ,"), rest[:match.start()] + " , " + rest[match.end():]
    for pattern in (_TO, _BEFORE):
        for match in pattern.finditer(rest):
            name = " ".join(_FILLER.sub(" ", _TRIP.sub(" ", match[1])).split()).strip(" ,'\"")
            if len(name) > 2:
                return Trip(name, start, **details)
    return None


def amend(text: str, old: Trip, today: date | None = None) -> Trip | None:
    """"make it 4 days", "with a budget of 20k": the same trip, changed."""
    if len(text) > 100 or not re.match(r"\s*(ok(ay)?|no|and|but|now|please|,|\s)*(make|change|keep|instead|what if|for|with|under|within|budget|we are|start|add|only|from|i have|on)\b", text, re.I):
        return None
    details, rest = _details(text, today or date.today())
    if match := re.search(rf"\b(?:start(?:ing)?\s+)?from\s+({_NAME}){_END}", rest, re.I):
        details["start"] = match[1].strip(" ,")
    return replace(old, **details) if details else None


# ---------- the plan ----------

def split_days(sights: list[travel.Place], days: int) -> list[list[travel.Place]]:
    """Sights that lie together go on one day, so that a day is not spent on the road. The best day comes first."""
    left, out = sights[:days * SIGHTS_A_DAY], []
    size = max(1, math.ceil(len(left) / days)) if left else 0
    while left:
        first = max(left, key=lambda p: p.km)  # the farthest one decides: whatever is near it is seen on the way
        group = sorted(left, key=lambda p: travel.km_between((p.lat, p.lon), (first.lat, first.lon)))[:size]
        left = [p for p in left if p not in group]
        out.append(_in_order(group))
    return sorted(out, key=lambda g: -sum(p.score for p in g) / len(g))


def _in_order(group: list[travel.Place]) -> list[travel.Place]:
    """Begin near the middle of the town, then always the nearest next one."""
    left = sorted(group, key=lambda p: p.km)
    out = [left.pop(0)]
    while left:
        left.sort(key=lambda p: travel.km_between((p.lat, p.lon), (out[-1].lat, out[-1].lon)))
        out.append(left.pop(0))
    return out


def day_link(places: list[travel.Place]) -> str:
    """The whole day as one route in Google Maps."""
    at = [f"{p.name} {p.lat:.5f},{p.lon:.5f}" for p in places]
    if len(at) == 1:
        return travel.map_link(places[0])
    return "https://www.google.com/maps/dir/?" + urlencode({"api": 1, "origin": at[0], "destination": at[-1], **({"waypoints": "|".join(at[1:-1])} if at[1:-1] else {}), "travelmode": "driving"})


async def _forecast(client: httpx.AsyncClient, where: dict, first: date, days: int, today: date) -> dict[date, str]:
    """Forecasts reach 16 days. Beyond that there is none, and none is made up."""
    if (first - today).days > 15:
        return {}
    last = min(first + timedelta(days - 1), today + timedelta(15))
    try:
        d = (await client.get(FORECAST, params={"latitude": where["lat"], "longitude": where["lon"], "timezone": "auto", "start_date": first.isoformat(), "end_date": last.isoformat(),
                                                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})).raise_for_status().json()["daily"]
        return {date.fromisoformat(t): f"{d['temperature_2m_min'][n]:.0f} to {d['temperature_2m_max'][n]:.0f}°C, {SKY.get(d['weather_code'][n], '?')}"
                + (f", {d['precipitation_probability_max'][n]}% chance of rain" if d["precipitation_probability_max"][n] is not None else "") for n, t in enumerate(d["time"])}
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return {}


def _rated(p: travel.Place) -> str:
    return f"{p.name}" + (f" ({p.rating} from {p.reviews:,} ratings)" if p.rating else "")


async def plan(trip: Trip, client: httpx.AsyncClient | None = None, today: date | None = None) -> tuple[str, list[str]]:
    """The plan as text, and the names of its sights."""
    today, own = today or date.today(), client or httpx.AsyncClient(timeout=40)
    try:
        where, sights, _ = await travel.near(trip.to, "sights", 15, trip.days * SIGHTS_A_DAY, own)
        missing, extra = [], {}
        for kind, km, top in (("restaurants", 15, 20), ("hotels", 10, 4)):
            try:
                extra[kind] = (await travel.near(trip.to, kind, km, top, own))[1]
            except travel.TravelError:
                extra[kind] = []
                missing.append(kind)
        there = None
        if trip.start:
            try:
                there = await travel.route(trip.start, trip.to, client=own)
            except travel.TravelError:
                missing.append(f"the road from {trip.start}")
        first = trip.when or today + timedelta(1)
        sky = await _forecast(own, where, first, trip.days, today)
    finally:
        if client is None:
            await own.aclose()

    who = f" for {trip.people} people" if trip.people > 1 else ""
    lines = [f"{trip.days} day{'s' if trip.days > 1 else ''} in {where['name']}{who}" + (f", from {trip.when:%A %d %B %Y}" if trip.when else "")]
    if there:
        hours = f"{there['minutes'] // 60} h {there['minutes'] % 60} min" if there["minutes"] >= 60 else f"{there['minutes']} min"
        lines += ["", f"Getting there: {there['km']:,} km from {there['from']['name']}, about {hours} by road.", f"   Train and bus: {travel.directions_link(trip.to, 'transit', trip.start)}"]
        if there["minutes"] > 300 and trip.days <= 3:
            lines.append("   That is most of a day each way: travel overnight, or add a day.")
    groups = split_days(sights, trip.days)
    food = list(extra["restaurants"])
    for n in range(trip.days):
        day = first + timedelta(n)
        title = f"Day {n + 1}" + (f", {day:%A %d %B}" if trip.when else "")
        lines += ["", title + (f": {sky[day]}" if trip.when and day in sky else "")]
        if n >= len(groups):
            lines.append("   Free: I found no more rated sights within 15 km. Rest, or ask me for places around another town.")
            continue
        group = groups[n]
        for before, p in zip([None, *group], group, strict=False):
            gap = f", {travel.km_between((before.lat, before.lon), (p.lat, p.lon)):.1f} km on" if before else f", {p.km} km from the centre"
            lines.append(f"   - {_rated(p)}{gap}")
        middle = (sum(p.lat for p in group) / len(group), sum(p.lon for p in group) / len(group))
        if food:  # near enough to walk or a short ride, then the better one
            best = max(food, key=lambda p: p.score - travel.km_between((p.lat, p.lon), middle) / 3)
            food.remove(best)
            lines.append(f"   Eat: {_rated(best)}, {travel.km_between((best.lat, best.lon), middle):.1f} km away")
        lines.append(f"   Route: {day_link(group)}")
    if extra["hotels"]:
        lines += ["", "Stay (prices change daily, so look them up for your dates):"]
        lines += [f"   - {_rated(p)}, {p.km} km from the centre" + (f", {p.phone}" if p.phone else "") for p in extra["hotels"]]
    if trip.budget:
        each = trip.budget / trip.people / trip.days
        lines += ["", f"Money: ₹{trip.budget:,} is ₹{each:,.0f} for each person and day, with travel, room, food and entry all in it."]
    if not trip.when:
        lines += ["", "Tell me the date and I add the weather."]
    elif not sky:
        lines += ["", "The date is too far away for a forecast. Ask again within two weeks of it."]
    if missing:
        lines += ["", f"Could not be looked up now: {', '.join(missing)}."]
    lines += ["", f"Emergency: {travel.EMERGENCY.get(where['country'], '112')}. For days without signal, save {where['name']} in the phone's Trip tab before you leave.", "Distances between sights are straight lines. A map does not know what is closed in a season, or where the road ends and a trek begins: check that before you book."]
    return "\n".join(lines), [p.name for g in groups for p in g]


def in_conversation(said: list[str], today: date | None = None) -> Trip | None:
    """The trip his last message asks for, or changes."""
    trip, last = None, None
    for text in said:
        last = understand(text, today) or (amend(text, trip, today) if trip else None)
        trip = last or trip
    return last


def questions(trip: Trip, sights: list[str]) -> list[str]:
    """What maps do not know, for the web."""
    month = f"in {trip.when:%B %Y}" if trip.when else ""
    first = f"is {trip.to} open to visitors {month or 'all year'}, which months is it closed, how do you reach it at the end (road or trek), and is a permit or registration needed"
    out = [first] + ([f"entry fee, timings and closed day of {', '.join(sights[:4])} in {trip.to}"] if sights else [])
    return out + ([f"how to reach {trip.to} from {trip.start} by train and bus, with the fare"] if trip.start else [])
