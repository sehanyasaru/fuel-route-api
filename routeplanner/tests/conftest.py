import numpy as np
import pytest
from django.core.cache import cache

from routeplanner.models import FuelStation
from routeplanner.services import routing, stations
from routeplanner.services.geo import cumulative_miles
from routeplanner.services.routing import Route


@pytest.fixture(autouse=True)
def _isolate(settings):
    """Every test: empty cache, fresh station index, no real network geocoding."""
    settings.ROUTE_PLANNER = {**settings.ROUTE_PLANNER, "GEOCODER_FALLBACK": "off", "ROUTING_PROVIDER": "osrm"}
    cache.clear()
    stations.reset_index()
    yield
    cache.clear()
    stations.reset_index()


@pytest.fixture
def fake_router(monkeypatch):
    """Replaces the OSRM call with a straight-line route and counts how often it is hit."""
    calls = []

    def provider(start, finish):
        calls.append((start, finish))
        t = np.linspace(0, 1, 300)[:, None]
        coords = np.array(start) + t * (np.array(finish) - np.array(start))
        miles = float(cumulative_miles(coords)[-1])
        return Route(coords, miles, miles / 60, "fake")

    monkeypatch.setitem(routing.PROVIDERS, "osrm", provider)
    return calls


def make_station(opis_id, lat, lon, price, city="Town", state="IL"):
    return FuelStation.objects.create(opis_id=opis_id, name=f"STATION {opis_id}", address="I-80",
                                      city=city, state=state, retail_price=price, latitude=lat, longitude=lon)


@pytest.fixture
def corridor_stations(db):
    """Stations every ~80 miles on the straight line Chicago -> Denver, with varied prices."""
    start, finish = np.array([41.8781, -87.6298]), np.array([39.7392, -104.9903])
    rng = np.random.default_rng(3)
    for i, t in enumerate(np.linspace(0.0, 0.97, 13)):
        lat, lon = start + t * (finish - start)
        make_station(1000 + i, float(lat), float(lon), round(float(rng.uniform(2.9, 3.8)), 3))
