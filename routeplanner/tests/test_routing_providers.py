"""Provider responses are parsed exactly as documented (OSRM / OpenRouteService), no network."""
import numpy as np
import pytest

from routeplanner.services import routing
from routeplanner.services.geo import encode_polyline


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        return self._payload


PTS = np.array([[41.8781, -87.6298], [41.60, -90.50], [40.80, -96.70], [39.7392, -104.9903]])


def test_osrm_request_and_parse(monkeypatch):
    seen = {}

    def fake_get(url, params, headers, timeout):
        seen.update(url=url, params=params)
        return FakeResponse({"code": "Ok", "routes": [
            {"geometry": encode_polyline(PTS, 6), "distance": 1_609_344.0, "duration": 54_000.0}]})

    monkeypatch.setattr(routing._session, "get", fake_get)
    route, calls = routing.get_route(tuple(PTS[0]), tuple(PTS[-1]))
    assert calls == 1
    assert "/route/v1/driving/-87.629800,41.878100;-104.990300,39.739200" in seen["url"]
    assert seen["params"]["geometries"] == "polyline6" and seen["params"]["overview"] == "full"
    assert np.allclose(route.coords, PTS, atol=1e-6)
    assert route.duration_hours == pytest.approx(15.0)

    # second identical request is served from cache: no HTTP call
    monkeypatch.setattr(routing._session, "get", lambda *a, **k: pytest.fail("should be cached"))
    again, calls = routing.get_route(tuple(PTS[0]), tuple(PTS[-1]))
    assert calls == 0 and np.allclose(again.coords, route.coords)


def test_osrm_no_route(monkeypatch):
    monkeypatch.setattr(routing._session, "get",
                        lambda *a, **k: FakeResponse({"code": "NoRoute", "message": "Impossible route"}, 400))
    with pytest.raises(routing.RoutingError, match="NoRoute"):
        routing.get_route((21.3, -157.8), (41.8, -87.6))


def test_ors_request_and_parse(settings, monkeypatch):
    settings.ROUTE_PLANNER = {**settings.ROUTE_PLANNER, "ROUTING_PROVIDER": "ors", "ORS_API_KEY": "k"}
    seen = {}

    def fake_post(url, json, headers, timeout):
        seen.update(url=url, json=json, headers=headers)
        return FakeResponse({"features": [{
            "geometry": {"coordinates": [[lon, lat] for lat, lon in PTS]},
            "properties": {"summary": {"distance": 1_609_344.0, "duration": 36_000.0}}}]})

    monkeypatch.setattr(routing._session, "post", fake_post)
    route, calls = routing.get_route(tuple(PTS[0]), tuple(PTS[-1]))
    assert calls == 1 and route.provider == "ors"
    assert seen["url"].endswith("/v2/directions/driving-hgv/geojson")
    assert seen["json"]["coordinates"][0] == [-87.6298, 41.8781]
    assert seen["headers"]["Authorization"] == "k"
    assert np.allclose(route.coords, PTS)
