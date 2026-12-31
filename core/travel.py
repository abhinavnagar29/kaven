"""Travel partner (ADR 040): places within a distance, the best of them, the way there, and a pack for places without internet.

Sources. OpenStreetMap, free and without an account: where things are, phone numbers, websites, routes. It has
no ratings and no prices. With a Google Places key (TRAVO_GOOGLE_PLACES_KEY) also ratings and reviews. Prices
of rooms change by the hour and are only ever quoted from a page found now, with its link.
Only the place he asks about leaves this machine.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from core.config import get_settings

AGENT = {"User-Agent": "TRAVO/1.0 (personal assistant)"}
NOMINATIM, OSRM = "https://nominatim.openstreetmap.org", "https://routing.openstreetmap.de"
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
GOOGLE = "https://places.googleapis.com/v1/places:"
GOOGLE_ROUTES = "https://routes.googleapis.com/directions/v2:computeRoutes"
MAX_KM = 50


class TravelError(ValueError):
    pass


@dataclass(frozen=True)
class Kind:
    words: str  # as a regular expression
    osm: tuple[str, ...]
    google: tuple[str, ...] = ()


KINDS = {
    "hotels": Kind(r"hotels?|lodges?|guest ?houses?|hostels?|resorts?|homestays?|places? to stay|stay|rooms?|accommodation", ('tourism~"^(hotel|guest_house|hostel|motel|resort|apartment)$"',), ("lodging",)),
    "restaurants": Kind(r"restaurants?|food|dinner|lunch|breakfast|eat|dhabas?|eateries", ('amenity~"^(restaurant|fast_food|food_court)$"',), ("restaurant",)),
    "cafes": Kind(r"caf[eé]s?|coffee|tea", ('amenity="cafe"',), ("cafe",)),
    "sights": Kind(r"sights?|monuments?|tourist (places|spots|attractions)|attractions?|places? (to|i can) (visit|see)|things to (do|see)|temples?|forts?|museums?|palaces?|historical?|sightseeing",
                   ('tourism~"^(attraction|museum|viewpoint|gallery|zoo|theme_park)$"', 'historic~"^(monument|memorial|fort|castle|palace|ruins|archaeological_site|temple|tomb)$"'),
                   ("tourist_attraction", "museum", "historical_landmark")),
    "hospitals": Kind(r"hospitals?|doctors?|clinics?|emergency", ('amenity~"^(hospital|clinic|doctors)$"',), ("hospital",)),
    "pharmacies": Kind(r"pharmac(y|ies)|medical (store|shop)s?|chemists?|medicines?", ('amenity="pharmacy"',), ("pharmacy",)),
    "police": Kind(r"police", ('amenity="police"',), ("police",)),
    "atms": Kind(r"atms?|cash|banks?", ('amenity~"^(atm|bank)$"',), ("atm",)),
    "fuel": Kind(r"petrol( pumps?)?|fuel|gas stations?|diesel|ev charg\w+|charging stations?", ('amenity~"^(fuel|charging_station)$"',), ("gas_station",)),
    "transport": Kind(r"(railway|train|bus|metro) stations?|bus stops?|airports?|taxi stands?", ('railway="station"', 'amenity="bus_station"', 'aeroway="aerodrome"'), ("train_station", "bus_station", "airport")),
    "toilets": Kind(r"toilets?|washrooms?|restrooms?", ('amenity="toilets"',)),
    "shops": Kind(r"malls?|supermarkets?|grocery|groceries|markets?|shopping", ('shop~"^(supermarket|mall|convenience|department_store)$"', 'amenity="marketplace"'), ("shopping_mall", "supermarket")),
    "parks": Kind(r"parks?|gardens?|lakes?|beach(es)?|waterfalls?", ('leisure~"^(park|garden|nature_reserve)$"', 'natural~"^(beach|peak)$"', 'waterway="waterfall"'), ("park",)),
}
EMERGENCY = {"India": "112 (all emergencies), 108 ambulance, 100 police, 101 fire, 1091 women's helpline, 1363 tourist helpline"}


@dataclass
class Place:
    name: str
    lat: float
    lon: float
    km: float
    kind: str = ""
    rating: float | None = None
    reviews: int = 0
    price: str = ""
    address: str = ""
    phone: str = ""
    website: str = ""
    said: list[str] = field(default_factory=list)  # what reviewers wrote
    score: float = 0.0

    @property
    def map(self) -> str:
        return map_link(self)


def map_link(p: Place) -> str:
    return "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": f"{p.name} {p.lat:.5f},{p.lon:.5f}"})


def directions_link(to: str, by: str = "driving", start: str = "") -> str:
    """Opens the Google Maps app on a phone, the website on a laptop. Without a start it uses where he is."""
    return "https://www.google.com/maps/dir/?" + urlencode({"api": 1, **({"origin": start} if start else {}), "destination": to, "travelmode": by})


def satellite_link(lat: float, lon: float) -> str:
    return "https://www.google.com/maps/@?" + urlencode({"api": 1, "map_action": "map", "center": f"{lat},{lon}", "zoom": 16, "basemap": "satellite"})


def km_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def google_key() -> str | None:
    """The key, if there is one and this month's limit is not used up. Each call to this counts as one request."""
    s = get_settings()
    if not s.google_places_key or not s.google_places_key.get_secret_value():
        return None
    path, month = Path(s.data_dir) / "google-usage.json", f"{datetime.now():%Y-%m}"
    try:
        used = json.loads(path.read_text(encoding="utf-8")).get(month, 0)
    except (OSError, ValueError):
        used = 0
    if used >= s.google_monthly_limit:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({month: used + 1}), encoding="utf-8")
    return s.google_places_key.get_secret_value()


async def _google_post(client: httpx.AsyncClient, url: str, key: str, fields: str, body: dict) -> dict:
    return await _json(client, "POST", url, "Google Maps", headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": fields}, json={"languageCode": "en"} | body)


_last_lookup = 0.0
_places: dict[str, dict] = {}


async def _json(client: httpx.AsyncClient, method: str, url: str, what: str, **kw) -> dict | list:
    try:
        reply = await client.request(method, url, **kw)
        reply.raise_for_status()
        return reply.json()
    except httpx.HTTPStatusError as exc:
        raise TravelError(f"{what} answered with an error ({exc.response.status_code}); try again in a minute") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise TravelError(f"{what} did not answer; check the internet connection") from exc


async def locate(client: httpx.AsyncClient, place: str) -> dict:
    """{name, lat, lon, country}. The service asks for at most one question a second, and gets that."""
    global _last_lookup
    if match := re.fullmatch(r"\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*", place):
        return {"name": "where you are", "lat": float(match[1]), "lon": float(match[2]), "country": ""}
    key = " ".join(place.lower().split())
    if key not in _places and (secret := google_key()):
        try:
            data = await _google_post(client, GOOGLE + "searchText", secret, "places.displayName,places.location,places.formattedAddress",
                                      {"textQuery": place, "regionCode": get_settings().home_country.upper(), "maxResultCount": 1})
            if data.get("places"):
                p = data["places"][0]
                address = p.get("formattedAddress", "")
                _places[key] = {"name": p["displayName"]["text"], "lat": p["location"]["latitude"], "lon": p["location"]["longitude"],
                                "full": f"{p['displayName']['text']}, {address}", "country": address.split(", ")[-1]}
        except TravelError:
            pass  # the free service may still know it
    if key not in _places:
        # Asked twice, in his country and everywhere: "Kedarnath temple" is also a small shrine in Nepal, "Paris" is not in India
        found, home = [], get_settings().home_country
        for only in ({"countrycodes": home}, {}) if home else ({},):
            await asyncio.sleep(max(0.0, _last_lookup + 1.1 - time.monotonic()))
            _last_lookup = time.monotonic()
            found += await _json(client, "GET", f"{NOMINATIM}/search", "the place search", headers=AGENT | {"Accept-Language": "en"},
                                 params={"q": place, "format": "jsonv2", "limit": 8, "addressdetails": 1, "extratags": 1, **only})
        if not found:
            raise TravelError(f"I cannot find a place called {place}. Add the city, like 'Malviya Nagar, Jaipur'")
        # "Malviya Nagar" is an area, and also a park and a few shops named after it: he means the area
        found.sort(key=lambda f: -(f.get("importance") or 0) - 0.15 * ("wikidata" in (f.get("extratags") or {})) - 0.15 * (f.get("address", {}).get("country_code") == home) - 0.1 * (f.get("category") in ("place", "boundary")))
        _places[key] = {"name": found[0].get("name") or place, "lat": float(found[0]["lat"]), "lon": float(found[0]["lon"]),
                        "full": found[0].get("display_name", ""),
                        # none of them is known enough to be the obvious one
                        "others": [f.get("display_name", "")[:110] for f in found[1:4]] if (found[0].get("importance") or 0) < 0.1 and len(found) > 1 else [], "country": found[0].get("address", {}).get("country", "")}
    return _places[key]


async def _osm(client: httpx.AsyncClient, kind: str, centre: tuple[float, float], km: float, limit: int = 120) -> list[Place]:
    return _described(await _elements(client, KINDS[kind].osm, centre, km, limit), kind, centre, km)


async def _elements(client: httpx.AsyncClient, tags: tuple[str, ...], centre: tuple[float, float], km: float, limit: int) -> list[dict]:
    around = f"(around:{round(km * 1000)},{centre[0]:.5f},{centre[1]:.5f})"
    query = "[out:json][timeout:40];(" + "".join(f"nwr{around}[{tag}];" for tag in tags) + f");out center tags {limit};"
    problem = None
    for server in OVERPASS:
        try:
            return (await _json(client, "POST", server, "the map service", data={"data": query}, headers=AGENT)).get("elements", [])
        except TravelError as exc:
            problem = exc
    raise problem  # type: ignore[misc]


def _is(item: dict, kind: str) -> bool:
    """The same test the map service makes, for sorting one big answer into kinds."""
    tags = item.get("tags", {})
    for rule in KINDS[kind].osm:
        key, sign, value = re.fullmatch(r'(\w+)(~|=)"(.+)"', rule).groups()  # type: ignore[union-attr]
        if key in tags and (re.search(value, tags[key]) if sign == "~" else tags[key] == value):
            return True
    return False


def _described(elements: list[dict], kind: str, centre: tuple[float, float], km: float) -> list[Place]:
    out, seen = [], set()
    for item in elements:
        tags, spot = item.get("tags", {}), item.get("center", item)
        name = tags.get("name:en") or tags.get("name") or (tags.get("operator", kind[:-1]) if kind in ("atms", "toilets", "fuel", "police") else "")
        if not name or "lat" not in spot or (kind == "hotels" and re.search(r"\b(boy'?s|girl'?s|ladies|student'?s?|pg|working women)\b", name, re.I)):
            continue
        distance = km_between(centre, (spot["lat"], spot["lon"]))
        if (name.lower(), round(distance, 1)) in seen:
            continue
        seen.add((name.lower(), round(distance, 1)))
        stars = f"{tags['stars']} stars" if tags.get("stars", "").strip()[:1].isdigit() else ""
        about = tags.get("cuisine", "").replace(";", ", ").replace("_", " ") or tags.get("historic", "") or tags.get("tourism", "").replace("_", " ")
        out.append(Place(name, spot["lat"], spot["lon"], round(distance, 2), ", ".join(x for x in (about if about not in ("hotel", "yes", "attraction") else "", stars) if x),
                         address=" ".join(tags[k] for k in ("addr:housenumber", "addr:street", "addr:suburb") if k in tags),
                         phone=tags.get("phone", tags.get("contact:phone", "")), website=tags.get("website", tags.get("contact:website", ""))))
        # without ratings: nearer is better, and so is a place that people took the trouble to describe
        known = sum(k in tags for k in ("website", "contact:website", "phone", "contact:phone", "opening_hours", "stars", "wikipedia", "wikidata", "cuisine", "addr:street"))
        out[-1].score = known * 0.35 + (2 if "wikipedia" in tags or "wikidata" in tags else 0) - 2 * distance / max(km, 0.1)
    return out


async def _google(client: httpx.AsyncClient, kind: str, centre: tuple[float, float], km: float, key: str) -> list[Place]:
    fields = "displayName,location,rating,userRatingCount,priceLevel,formattedAddress,nationalPhoneNumber,websiteUri,reviews,primaryTypeDisplayName,currentOpeningHours.openNow"
    data = await _google_post(client, GOOGLE + "searchNearby", key, ",".join("places." + f for f in fields.split(",")), {
        "includedTypes": list(KINDS[kind].google), "maxResultCount": 20, "rankPreference": "POPULARITY",
        "locationRestriction": {"circle": {"center": {"latitude": centre[0], "longitude": centre[1]}, "radius": km * 1000}}})
    out = []
    for p in data.get("places", []):
        spot = p["location"]
        distance = km_between(centre, (spot["latitude"], spot["longitude"]))
        is_open = p.get("currentOpeningHours", {}).get("openNow")
        about = ", ".join(x for x in (p.get("primaryTypeDisplayName", {}).get("text", ""), "open now" if is_open else "closed now" if is_open is False else "") if x)
        out.append(Place(p["displayName"]["text"], spot["latitude"], spot["longitude"], round(distance, 2), about, p.get("rating"),
                         p.get("userRatingCount", 0), {"PRICE_LEVEL_INEXPENSIVE": "cheap", "PRICE_LEVEL_MODERATE": "moderate", "PRICE_LEVEL_EXPENSIVE": "expensive",
                                                       "PRICE_LEVEL_VERY_EXPENSIVE": "very expensive"}.get(p.get("priceLevel", ""), ""),
                         p.get("formattedAddress", ""), p.get("nationalPhoneNumber", ""), p.get("websiteUri", ""),
                         [r["text"]["text"][:400] for r in p.get("reviews", [])[:5] if r.get("text", {}).get("text")]))
        out[-1].score = fair_rating(out[-1].rating, out[-1].reviews) - 0.4 * distance / max(km, 0.1)
    return out


def fair_rating(rating: float | None, count: int) -> float:
    """5.0 from 3 people is worth less than 4.5 from 2,000. So every place starts with 50 imaginary average ratings."""
    return (50 * 3.9 + (rating or 3.9) * count) / (50 + count)


async def near(place: str, kind: str, km: float = 3, top: int = 8, client: httpx.AsyncClient | None = None) -> tuple[dict, list[Place], bool]:
    """(where, the best places within km, whether there are ratings)"""
    if kind not in KINDS:
        raise TravelError(f"I can look for {', '.join(KINDS)}")
    km = max(0.2, min(MAX_KM, km))
    own = client or httpx.AsyncClient(timeout=40)
    try:
        where = await locate(own, place)
        centre, rated, found = (where["lat"], where["lon"]), False, []
        if KINDS[kind].google and (secret := google_key()):
            try:
                found, rated = await _google(own, kind, centre, km, secret), True
            except TravelError:
                pass
        if not rated:
            found = await _osm(own, kind, centre, km)
        found = [p for p in found if p.km <= km]
        return where, sorted(found, key=lambda p: -p.score)[:top], rated
    finally:
        if client is None:
            await own.aclose()


async def _google_route(client: httpx.AsyncClient, a: dict, b: dict, by: str, key: str, start: str, to: str) -> dict:
    """With the traffic of this moment."""
    point = lambda x: {"location": {"latLng": {"latitude": x["lat"], "longitude": x["lon"]}}}  # noqa: E731
    mode = {"driving": "DRIVE", "walking": "WALK", "bicycling": "BICYCLE", "transit": "TRANSIT"}[by]
    data = await _google_post(client, GOOGLE_ROUTES, key, "routes.duration,routes.distanceMeters,routes.polyline.geoJsonLinestring,routes.legs.steps.navigationInstruction,routes.legs.steps.distanceMeters",
                              {"origin": point(a), "destination": point(b), "travelMode": mode, "polylineEncoding": "GEO_JSON_LINESTRING", **({"routingPreference": "TRAFFIC_AWARE"} if mode == "DRIVE" else {})})
    best = data["routes"][0]
    steps = [(s.get("navigationInstruction", {}).get("instructions", ""), s.get("distanceMeters", 0)) for leg in best["legs"] for s in leg["steps"]]
    return {"from": a, "to": b, "by": by, "km": round(best["distanceMeters"] / 1000, 1), "minutes": round(int(best["duration"].rstrip("s")) / 60), "traffic": mode == "DRIVE",
            "turns": [f"{' '.join(text.split())}, {metres / 1000:.1f} km" for text, metres in steps if text and metres > max(300, best["distanceMeters"] / 60)][:14],
            "line": [[round(y, 5), round(x, 5)] for x, y in best["polyline"]["geoJsonLinestring"]["coordinates"]],
            "link": directions_link(f"{b['lat']},{b['lon']}" if b["name"] == "where you are" else to, by, "" if a["name"] == "where you are" else start)}


async def route(start: str, to: str, by: str = "driving", client: httpx.AsyncClient | None = None) -> dict:
    """Distance, time, main turns and the line on the map."""
    path, profile = {"driving": ("routed-car", "driving"), "walking": ("routed-foot", "foot"), "bicycling": ("routed-bike", "bike")}.get(by, ("routed-car", "driving"))
    own = client or httpx.AsyncClient(timeout=40)
    try:
        a, b = await locate(own, start), await locate(own, to)
        if secret := google_key():
            try:
                return await _google_route(own, a, b, by, secret, start, to)
            except (TravelError, KeyError, IndexError):
                pass
        if by == "transit":
            raise TravelError(f"I have no train and bus times without a Google key. This link shows them: {directions_link(to, by, start)}")
        data = await _json(own, "GET", f"{OSRM}/{path}/route/v1/{profile}/{a['lon']},{a['lat']};{b['lon']},{b['lat']}", "the route service", headers=AGENT,
                           params={"overview": "simplified", "geometries": "geojson", "steps": "true"})
        if data.get("code") != "Ok":
            raise TravelError(f"there is no way {by} from {a['name']} to {b['name']}")
        best = data["routes"][0]
        steps = [(s["name"] or s.get("ref", ""), s["distance"], s["maneuver"]) for leg in best["legs"] for s in leg["steps"]]
        turns = [f"{(m.get('modifier') or m['type']).capitalize()} onto {name}, {metres / 1000:.1f} km" for name, metres, m in steps if name and metres > max(300, best["distance"] / 60)]
        return {"from": a, "to": b, "by": by, "km": round(best["distance"] / 1000, 1), "minutes": round(best["duration"] / 60), "turns": turns[:14],
                "line": [[round(y, 5), round(x, 5)] for x, y in best["geometry"]["coordinates"]],
                "link": directions_link(f"{b['lat']},{b['lon']}" if b["name"] == "where you are" else to, by, "" if a["name"] == "where you are" else start)}
    finally:
        if client is None:
            await own.aclose()


async def about(place: str, client: httpx.AsyncClient | None = None) -> str:
    """Any place on the map: what it is, where, and links to look at it and go there."""
    own = client or httpx.AsyncClient(timeout=40)
    try:
        spot = await locate(own, place)
    finally:
        if client is None:
            await own.aclose()
    at = f"{spot['lat']:.5f},{spot['lon']:.5f}"
    if spot.get("others"):
        return (f"Several places have this name and I cannot tell which one you mean:\n- " + "\n- ".join([spot["full"][:110], *spot["others"]])
                + f"\nAdd the state or district. Google Maps usually picks the well-known one: {link_for_search(place)}")
    return (f"{spot.get('full') or spot['name']}\nPosition: {at}\nMap: https://www.google.com/maps/search/?{urlencode({'api': 1, 'query': at})}\n"
            f"Satellite view: {satellite_link(spot['lat'], spot['lon'])}\nGo there: {directions_link(at)}")


def places_text(where: dict, kind: str, km: float, found: list[Place], rated: bool) -> str:
    if not found:
        return f"No {kind} on the map within {km:g} km of {where['name']}. Try a larger distance."
    lines = [f"Best {kind} within {km:g} km of {where['name']}" + (" (by Google rating, how many people rated, and distance):" if rated else ":")]
    for n, p in enumerate(found, 1):
        facts = [f"{p.rating} from {p.reviews:,} ratings" if p.rating else "", p.kind, p.price, f"{p.km:g} km", p.phone]
        lines.append(f"{n}. {p.name}: {', '.join(f for f in facts if f)}\n   {p.map}")
    if not rated and KINDS[kind].google:
        lines.append("These come from OpenStreetMap, which has no ratings: the order is by distance and how well each place is described. "
                     "The map links show reviews. With a Google Places key I can rank by reviews myself.")
    return "\n".join(lines)


def route_text(r: dict) -> str:
    hours, minutes = divmod(r["minutes"], 60)
    return (f"{r['from']['name']} to {r['to']['name']}: {r['km']:g} km, about {f'{hours} h ' if hours else ''}{minutes} min {r['by']}, {'with the traffic now' if r.get('traffic') else 'without traffic'}.\n"
            + "\n".join(f"- {t}" for t in r["turns"][:8]) + f"\nNavigate: {r['link']}")


# ---------- understanding a request ----------

_KM = re.compile(r"(\d+(?:\.\d+)?)\s*(km|kms|kilomet\w*|m|met(?:er|re)s?)\b", re.I)
_NEAR = re.compile(r"\b(?:near|around|close to|nearby|in|at|within|of|from|to)\s+(?!(?:a |the )?\d|a radius|radius)(.+)$", re.I)
_HERE = re.compile(r"\b(near me|around me|nearby|near by|my location|here|close by|nearest|closest)\b", re.I)
_ROUTE = re.compile(r"\b(?:directions?|route|way|reach|navigate|navigation|how (?:do i|to) (?:get|reach|go)|take me|distance|drive|go|maps?)\b.*?\b(?:from\s+(?P<a>.+?)\s+to|to|for)\s+(?P<b>.+?)(?:\s+(?:by|on)\s+(?P<how>\w+))?[?.!]*$", re.I)
_FAR = re.compile(r"\b(?:how far (?:is|are)\s+(?P<b>.+?)\s+from\s+(?P<a>.+?)|distance\s+(?:between|from)\s+(?P<c>.+?)\s+(?:and|to)\s+(?P<d>.+?)|how (?:do i|to|can i) reach\s+(?P<e>.+?)(?:\s+from\s+(?P<f>.+?))?|how far is\s+(?P<g>.+?))(?:\s+by\s+\w+)?[?.!]*$", re.I)
_SOFTWARE = re.compile(r"\b(code|github|docker|kubernetes|path/|folder|file|server|package|install|github|pdf|hotel management|restaurant app|database|api|engineer|developer|career|salary|job|exam)\b", re.I)


def understand(text: str) -> dict | None:
    """{"near": place or "", "kind", "km"} or {"from", "to", "by"}; None if it is not about places."""
    text = " ".join(text.split())
    if len(text) > 200 or _SOFTWARE.search(text):
        return None
    if match := re.search(r"\b(?:where is|where's|locate|(?:show|find|see|look up)(?: me)?(?: the)?(?: location of)?|location of|satellite (?:view|image|map) of)\s+(.+?)(?:\s+on (?:the |google )?maps?)?[?.!]*$", text, re.I):
        asked_map = re.search(r"\b(maps?|satellite|location|locate)\b", text, re.I) or re.match(r"\s*where(?: is|'s) (?!my\b|the (file|error|bug)|this|that)[A-Z\w]", text)
        if asked_map and not re.search(r"\b(my|file|pdf|resume|document|photo)\b", text, re.I) and not any(re.search(rf"\b(?:{k.words})\b.*\b(in|near|within|around)\b", text, re.I) for k in KINDS.values()):
            return {"where": re.sub(r"^(the|a)\s+", "", match[1], flags=re.I).strip(" ,.?!")}
    kind = next((k for k, v in KINDS.items() if re.search(rf"\b(?:{v.words})\b", text, re.I)), None)
    if (match := _FAR.search(text)) and not (kind and _HERE.search(text)):
        g = match.groupdict()
        end = g["b"] or g["d"] or g["e"] or g["g"]
        if not re.search(r"\b(goal|target|level|my|an? agreement|conclusion|him|her|them|you|out)\b", end, re.I):
            return {"from": (g["a"] or g["c"] or g["f"] or "").strip(" ,.?!"), "to": end.strip(" ,.?!"), "by": "driving", "phone": False}
    if (match := re.search(r"\b(?:way|directions?|route|take me|navigate) to (?:the )?(airport|(?:railway|bus|metro|train) station)\b(?!\s+(?:in|of))", text, re.I)):
        return {"from": "", "to": match[1], "by": "driving", "phone": bool(re.search(r"\bphone\b", text, re.I))}
    if kind and re.search(r"\b(prices?|rates?|costs?|news)\b", text, re.I) and kind == "fuel":
        return None  # the price of petrol is a question for the web
    if not kind and (match := _ROUTE.search(text)) and not re.search(r"\b(learn|switch|convert|prepare|apply)\b", text, re.I):
        how = (match["how"] or "").lower()
        by = "walking" if how in ("foot", "walk", "walking") or re.search(r"\bwalk", text, re.I) else "bicycling" if how in ("bicycle", "cycle") else "transit" if how in ("train", "bus", "metro") else "driving"
        clean = lambda s: re.sub(r"\b(on|in) (my )?(phone|google maps|maps|laptop)\b.*$", "", s or "", flags=re.I).strip(" ,.?!")  # noqa: E731
        if to := clean(match["b"]):
            return {"from": clean(match["a"]), "to": to, "by": by, "phone": bool(re.search(r"\bphone\b", text, re.I))}
    if not kind or re.search(r"\b(what is|who|why|define|meaning|history of|recipe|cook)\b", text, re.I):
        return None
    km = 3.0
    if match := _KM.search(text):
        km = float(match[1]) / (1 if match[2].lower().startswith("k") else 1000)
        text = text[:match.start()] + " " + text[match.end():]
    here = bool(_HERE.search(text))
    rest = re.sub(r"\b(within|inside|in)\s+(a\s+)?(radius|range|distance)?\s*(of\s*)?(?=\s|$)(?=\s*(of|from|around|near|$))", " ", _HERE.sub(" ", text), flags=re.I)
    rest = re.sub(r"\b(please|under|below|less than|upto|up to)\b.*$", "", rest, flags=re.I)
    place = match[1] if (match := _NEAR.search(rest)) else ""
    place = re.sub(rf"\b(?:{KINDS[kind].words})\b|\b(best|top|good|cheap|a|the|radius|within|which|are|is|there|with|rating|reviews?|visit|see|eat|stay)\b", " ", place, flags=re.I) if place else ""
    place = re.sub(r"^\s*(near|of|from|around|in|at|to)\b", " ", " ".join(place.split()), flags=re.I).strip(" ,.?!")
    if not place and not here:
        return None
    return {"near": "" if here and not place else place, "kind": kind, "km": km}


# ---------- the pack for places without internet ----------

async def pack(place: str, km: float = 10, start: str = "") -> dict:
    """Everything the phone can use on its own later: its GPS needs satellites, not the internet."""
    out: dict = {"made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "km": km, "places": {}, "missing": []}
    async with httpx.AsyncClient(timeout=60) as client:
        out["where"] = where = await locate(client, place)
        # One question for everything: this is a free service, shared by everyone. Two, so that a city full of
        # restaurants cannot crowd out the hospitals.
        centre = (where["lat"], where["lon"])
        for group in (("hospitals", "police", "pharmacies", "fuel", "atms", "transport", "toilets"), ("hotels", "restaurants", "sights")):
            try:
                elements = await _elements(client, tuple(rule for kind in group for rule in KINDS[kind].osm), centre, km, 1500)
            except TravelError:
                out["missing"] += group
                continue
            for kind in group:
                found = sorted(_described([e for e in elements if _is(e, kind)], kind, centre, km), key=lambda p: -p.score)[:40]
                out["places"][kind] = [{k: v for k, v in asdict(p).items() if v and k not in ("said", "score")} for p in found]
        if start:
            try:
                out["route"] = await route(start, place, client=client)
            except TravelError:
                out["missing"].append("route")
        try:
            from core.weather import weather
            out["weather"] = await weather(where["name"], client)
        except ValueError:
            out["missing"].append("weather")
    out["emergency"] = EMERGENCY.get(where["country"], "112 works in most countries, also without a SIM card's own network")
    folder = Path(get_settings().data_dir) / "trips"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "latest.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def link_for_search(text: str) -> str:
    return f"https://www.google.com/maps/search/{quote(text)}"
