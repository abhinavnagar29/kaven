"""The whole-trip planner: understanding the request, and building days from recorded map replies."""
from datetime import date

import httpx
import pytest

from core import trip
from core.config import get_settings
from tests.test_travel import services  # the same recorded map service

TODAY = date(2026, 12, 31)


@pytest.mark.parametrize("text,to,start,days,budget,people", [
    ("plan a 3 day trip to Hampi from Bangalore under 15000 for 2 people", "Hampi", "Bangalore", 3, 15000, 2),
    ("make an itinerary for Jaipur", "Jaipur", "", 2, None, 1),
    ("5 days trip to manali from delhi in budget of 20k with 3 friends", "manali", "delhi", 5, 20000, 4),
    ("i want a trip to leh for 7 days under 50k per person for 2 people", "leh", "", 7, 100000, 2),
    ("weekend trip from Jaipur to Ajmer", "Ajmer", "Jaipur", 2, None, 1),
])
def test_understands_the_request(text, to, start, days, budget, people):
    t = trip.understand(text, TODAY)
    assert t and t.to == to and t.start == start and t.days == days and t.budget == budget and t.people == people


@pytest.mark.parametrize("text", ["plan a trip", "what is round trip time", "write code for a trip planner",
                                  "cancel my trip to goa", "how was your trip", "distance from a to b"])
def test_leaves_other_things_alone(text):
    assert trip.understand(text, TODAY) is None


def test_follow_up_changes_the_same_trip():
    first = trip.understand("plan a 3 day trip to Hampi from Bangalore", TODAY)
    assert trip.in_conversation(["plan a 3 day trip to Hampi from Bangalore", "make it 4 days"], TODAY).days == 4
    assert trip.in_conversation(["trip to Hampi", "with a budget of 20k"], TODAY).budget == 20000
    assert trip.amend("what is the capital of peru", first, TODAY) is None


def test_days_are_grouped_so_a_day_is_not_spent_on_the_road():
    from core.travel import Place
    here = (0.0, 0.0)
    near = [Place(f"A{n}", 0.01 * n, 0.0, n) for n in range(3)]
    far = [Place(f"B{n}", 1.0 + 0.01 * n, 1.0, 150) for n in range(3)]
    groups = trip.split_days(near + far, 2)
    assert len(groups) == 2
    # each day's sights lie together, not one near and one 200 km away
    for g in groups:
        spread = max(trip.travel.km_between((a.lat, a.lon), (b.lat, b.lon)) for a in g for b in g)
        assert spread < 50


async def test_builds_a_plan_from_map_data(monkeypatch):
    monkeypatch.setenv("TRAVO_GOOGLE_PLACES_KEY", "")
    get_settings.cache_clear()
    trip.travel._places.clear()

    async def no_wait(_):
        pass
    monkeypatch.setattr(trip.travel.asyncio, "sleep", no_wait)

    async def no_forecast(*a, **k):
        return {}
    monkeypatch.setattr(trip, "_forecast", no_forecast)
    async with httpx.AsyncClient(transport=httpx.MockTransport(services)) as c:
        text, sights = await trip.plan(trip.Trip("Hampi", "Bangalore", 2), client=c, today=TODAY)
    assert "2 days in Hampi" in text and "Getting there" in text and "Emergency" in text
    assert "Route: https://www.google.com/maps/dir" in text
    # it names the web questions a map cannot answer, and never invents fees itself
    qs = trip.questions(trip.Trip("Hampi", "Bangalore"), sights)
    assert any("open to visitors" in q for q in qs) and any("by train and bus" in q for q in qs)
    assert "entry fee" not in text and "₹" not in text.split("Money")[0]
