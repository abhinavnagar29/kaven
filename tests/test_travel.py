"""Places, routes and trips, with the map services replaced by recorded shapes of their replies."""
import json

import httpx
import pytest

from core import travel
from core.config import get_settings


def spot(name, lat, lon, **tags):
    return {"type": "node", "lat": lat, "lon": lon, "tags": {"name": name, **tags}}


def services(request):
    host, params = request.url.host, dict(request.url.params)
    if "nominatim" in host:
        if params["q"] == "Nowhere":
            return httpx.Response(200, json=[])
        known = {"Kedarnath": ("in", 0.5), "Paris": ("fr", 0.9), "Old Temple": ("in", 0.0)}
        country, importance = known.get(params["q"], ("in", 0.4))
        if params.get("countrycodes") and country != "in":
            return httpx.Response(200, json=[{"lat": "20", "lon": "80", "name": "Paris Hotel", "category": "tourism", "importance": 0.0, "display_name": "Paris Hotel, India", "address": {"country_code": "in", "country": "India"}}])
        return httpx.Response(200, json=[{"lat": "22.75", "lon": "75.89", "name": params["q"], "category": "place", "importance": importance, "display_name": f"{params['q']}, {n}", "address": {"country_code": country, "country": "India" if country == "in" else "France"}} for n in "AB"])
    if "overpass" in host:
        return httpx.Response(200, json={"elements": [spot("Plain", 22.7501, 75.8901, tourism="hotel"), spot("Described", 22.752, 75.892, tourism="hotel", website="w", phone="1", stars="4"),
                                                      spot("Shree Girls Hostel", 22.75, 75.89, tourism="hostel"), spot("Too far", 22.9, 75.89, tourism="hotel")]})
    if "places.googleapis" in host:
        assert request.headers["x-goog-api-key"] == "key-1"
        body = json.loads(request.content)
        if "textQuery" in body:
            return httpx.Response(200, json={"places": [{"displayName": {"text": "Kedarnath Temple"}, "location": {"latitude": 30.735, "longitude": 79.067}, "formattedAddress": "Kedarnath, Uttarakhand, India"}]})
        place = lambda n, r, c: {"displayName": {"text": n}, "location": {"latitude": 30.735, "longitude": 79.067}, "rating": r, "userRatingCount": c, "currentOpeningHours": {"openNow": True}}  # noqa: E731
        return httpx.Response(200, json={"places": [place("Three friends", 5.0, 3), place("Loved by many", 4.5, 2000)]})
    if "routing" in host:
        return httpx.Response(200, json={"code": "Ok", "routes": [{"distance": 56700, "duration": 3300, "geometry": {"coordinates": [[75.89, 22.75], [75.78, 23.17]]},
                                                                  "legs": [{"steps": [{"name": "Ajmer Road", "distance": 42000, "maneuver": {"type": "turn", "modifier": "right"}}]}]}]})
    return httpx.Response(500)


@pytest.fixture
async def client(monkeypatch):
    travel._places.clear()
    monkeypatch.setenv("TRAVO_GOOGLE_PLACES_KEY", "")
    get_settings.cache_clear()

    async def no_wait(_):
        pass
    monkeypatch.setattr(travel.asyncio, "sleep", no_wait)
    async with httpx.AsyncClient(transport=httpx.MockTransport(services)) as c:
        yield c


async def test_only_places_inside_the_distance_and_no_student_hostels(client):
    where, found, rated = await travel.near("Malviya Nagar", "hotels", 2, client=client)
    assert [p.name for p in found] == ["Described", "Plain"] and not rated and all(p.km <= 2 for p in found)
    text = travel.places_text(where, "hotels", 2, found, rated)
    assert "4 stars" in text and "has no ratings" in text and "https://www.google.com/maps/search/?api=1" in text


async def test_with_a_key_many_good_ratings_beat_a_few_perfect_ones(client, monkeypatch):
    monkeypatch.setenv("TRAVO_GOOGLE_PLACES_KEY", "key-1")
    monkeypatch.setenv("TRAVO_GOOGLE_MONTHLY_LIMIT", "2")
    get_settings.cache_clear()
    where, found, rated = await travel.near("kedarnath temple", "hotels", 2, client=client)
    assert where["full"].endswith("Uttarakhand, India") and rated and [p.name for p in found] == ["Loved by many", "Three friends"]
    assert "4.5 from 2,000 ratings, open now" in travel.places_text(where, "hotels", 2, found, rated)
    assert travel.google_key() is None  # the limit he set is reached: nothing more is sent, or billed


async def test_picks_the_known_place_and_admits_when_it_cannot(client):
    assert (await travel.locate(client, "Paris"))["country"] == "France"
    text = await travel.about("Old Temple", client)
    assert text.startswith("Several places have this name") and "google.com/maps/search/Old%20Temple" in text
    assert "Satellite view: https" in await travel.about("Kedarnath", client)
    with pytest.raises(travel.TravelError, match="Add the city"):
        await travel.locate(client, "Nowhere")


async def test_a_route_has_distance_time_turns_and_a_link(client):
    text = travel.route_text(await travel.route("Jaipur", "Ajmer", client=client))
    assert "56.7 km, about 55 min driving, without traffic" in text and "Right onto Ajmer Road, 42.0 km" in text and "origin=Jaipur&destination=Ajmer" in text
    with pytest.raises(travel.TravelError, match="no train and bus times"):
        await travel.route("Jaipur", "Ajmer", "transit", client)


@pytest.mark.parametrize("text,want", [
    ("best hotels in Malviya Nagar Jaipur within 2 km", {"near": "Malviya Nagar Jaipur", "kind": "hotels", "km": 2.0}), ("hotels near me", {"near": "", "kind": "hotels", "km": 3.0}),
    ("restaurants within 500 m of Chandpole Jaipur", {"near": "Chandpole Jaipur", "kind": "restaurants", "km": 0.5}), ("places to visit around Kanpur", {"near": "Kanpur", "kind": "sights", "km": 3.0}),
    ("route from Jaipur to Ajmer by train", {"from": "Jaipur", "to": "Ajmer", "by": "transit", "phone": False}), ("open google maps to Hampi on my phone", {"from": "", "to": "Hampi", "by": "driving", "phone": True}),
    ("where is Hampi", {"where": "Hampi"}), ("show me Taj Mahal on the map", {"where": "Taj Mahal"}),
    ("what is a hotel", None), ("where is my resume", None), ("how to go from junior to senior engineer", None), ("build a hotel management app", None), ("where is the bug", None)])
def test_understands_requests_about_places(text, want):
    assert travel.understand(text) == want


def test_distances_are_right():
    assert travel.km_between((22.7196, 75.8577), (23.1765, 75.7885)) == pytest.approx(51.3, abs=0.5)


async def test_a_trip_is_saved_whole_with_two_requests(client, monkeypatch, tmp_path):
    asked = []

    def answer(request):
        if "overpass" in request.url.host:
            asked.append(1)
            return httpx.Response(200, json={"elements": [spot("City Hospital", 22.75, 75.89, amenity="hospital"), spot("Inn", 22.75, 75.89, tourism="hotel"), spot("Fort", 22.75, 75.89, historic="fort")]})
        return services(request)
    real = httpx.AsyncClient
    monkeypatch.setattr(travel.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer)))
    pack = await travel.pack("Kedarnath", 5, "Jaipur")
    assert len(asked) == 2 and pack["places"]["hospitals"][0]["name"] == "City Hospital" and [p["name"] for p in pack["places"]["sights"]] == ["Fort"]
    assert pack["route"]["km"] == 56.7 and "112" in pack["emergency"] and pack["missing"] == ["weather"]
    assert json.loads((tmp_path / "trips/latest.json").read_text()) == pack


async def test_google_is_always_asked_for_english():
    """Without it, directions near Hampi came back in Assamese."""
    import json
    sent = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: sent.append(json.loads(r.content)) or httpx.Response(200, json={}))) as client:
        await travel._google_post(client, travel.GOOGLE_ROUTES, "k", "x", {"travelMode": "DRIVE"})
    assert sent == [{"languageCode": "en", "travelMode": "DRIVE"}]
