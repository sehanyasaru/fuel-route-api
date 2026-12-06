import numpy as np
import pytest

from routeplanner.services import geocoding
from routeplanner.services.geo import (cumulative_miles, decode_polyline, densify, encode_polyline,
                                       haversine_miles)


def test_polyline_round_trip():
    pts = np.array([[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]])
    assert np.allclose(decode_polyline(encode_polyline(pts, 5), 5), pts)
    assert np.allclose(decode_polyline(encode_polyline(pts, 6), 6), pts)


def test_known_google_polyline():
    # Example from Google's polyline documentation (precision 5).
    pts = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5)
    assert np.allclose(pts, [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]])


def test_haversine_chicago_denver():
    assert haversine_miles(41.8781, -87.6298, 39.7392, -104.9903) == pytest.approx(920, abs=10)


def test_densify_limits_spacing_and_keeps_length():
    pts = np.array([[41.0, -100.0], [41.0, -95.0]])
    dense = densify(pts, 0.5)
    steps = np.diff(cumulative_miles(dense))
    assert steps.max() <= 0.5 + 1e-9
    assert cumulative_miles(dense)[-1] == pytest.approx(cumulative_miles(pts)[-1], rel=1e-3)


@pytest.mark.parametrize("text,label", [
    ("Chicago, IL", "Chicago, IL"),
    ("chicago il", "Chicago, IL"),
    ("Chicago, Illinois", "Chicago, IL"),
    ("St. Louis, MO", "Saint Louis, MO"),
    ("Fort Wayne, IN 46802", "Fort Wayne, IN"),
])
def test_city_state_offline(text, label):
    loc = geocoding.resolve(text)
    assert loc.source == "gazetteer" and loc.label == label


def test_coordinates_input():
    loc = geocoding.resolve(" 41.8781 , -87.6298 ")
    assert loc.source == "coordinates" and loc.lat == pytest.approx(41.8781)


@pytest.mark.parametrize("text", ["51.5074,-0.1278", "Toronto, ON", ""])
def test_rejects_non_us(text):
    with pytest.raises(geocoding.LocationError):
        geocoding.resolve(text)


def test_unknown_city_suggests_spelling():
    with pytest.raises(geocoding.LocationError, match="Did you mean: Albuquerque, NM"):
        geocoding.resolve("Albuquerqe, NM")


def test_nominatim_fallback_used_only_for_free_text(settings, monkeypatch):
    settings.ROUTE_PLANNER = {**settings.ROUTE_PLANNER, "GEOCODER_FALLBACK": "nominatim"}

    class Resp:
        def raise_for_status(self): pass
        def json(self): return [{"lat": "37.42", "lon": "-122.08", "display_name": "Mountain View, CA"}]

    calls = []
    monkeypatch.setattr(geocoding.requests, "get", lambda *a, **k: calls.append(k) or Resp())
    assert geocoding.resolve("Chicago, IL").source == "gazetteer"
    assert calls == []
    loc = geocoding.resolve("1600 Amphitheatre Parkway, Mountain View")
    assert loc.source == "nominatim" and len(calls) == 1
    assert calls[0]["params"]["countrycodes"] == "us"
