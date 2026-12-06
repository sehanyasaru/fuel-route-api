"""One call to a free routing API per (start, finish) pair, cached afterwards.

Providers
  * OSRM (default): public demo server, no API key. GET /route/v1/driving/...
  * OpenRouteService: free key at openrouteservice.org, set ROUTING_PROVIDER=ors
    and ORS_API_KEY=... Uses the heavy-goods-vehicle profile.

Both return the full route geometry and distance in a single request, which is
all the planner needs. Results are cached by rounded coordinates, so asking for
the same trip again makes zero external calls.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache

from .geo import cumulative_miles, decode_polyline

METERS_PER_MILE = 1609.344
logger = logging.getLogger(__name__)
_session = requests.Session()


class RoutingError(RuntimeError):
    """The routing provider failed or found no drivable route."""


@dataclass
class Route:
    coords: np.ndarray        # (N, 2) lat, lon
    distance_miles: float
    duration_hours: float
    provider: str

    def to_cache(self) -> dict:
        return {"coords": self.coords.round(6).tolist(), "distance_miles": self.distance_miles,
                "duration_hours": self.duration_hours, "provider": self.provider}

    @classmethod
    def from_cache(cls, data: dict) -> "Route":
        return cls(np.asarray(data["coords"], dtype=float), data["distance_miles"],
                   data["duration_hours"], data["provider"])


def _osrm(start: tuple[float, float], finish: tuple[float, float]) -> Route:
    cfg = settings.ROUTE_PLANNER
    url = (f"{cfg['OSRM_BASE_URL'].rstrip('/')}/route/v1/driving/"
           f"{start[1]:.6f},{start[0]:.6f};{finish[1]:.6f},{finish[0]:.6f}")
    try:
        resp = _session.get(url, params={"overview": "full", "geometries": "polyline6", "steps": "false"},
                            headers={"User-Agent": cfg["USER_AGENT"]}, timeout=cfg["HTTP_TIMEOUT_SECONDS"])
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("routing request failed: %s", exc)
        raise RoutingError("The routing service is unavailable right now. Please try again shortly.") from exc
    if data.get("code") != "Ok" or not data.get("routes"):
        raise RoutingError(f"No drivable route found ({data.get('code', resp.status_code)}: "
                           f"{data.get('message', 'unknown error')}).")
    r = data["routes"][0]
    return Route(decode_polyline(r["geometry"], 6), r["distance"] / METERS_PER_MILE, r["duration"] / 3600, "osrm")


def _ors(start: tuple[float, float], finish: tuple[float, float]) -> Route:
    cfg = settings.ROUTE_PLANNER
    if not cfg["ORS_API_KEY"]:
        raise RoutingError("ROUTING_PROVIDER=ors requires ORS_API_KEY.")
    url = f"{cfg['ORS_BASE_URL'].rstrip('/')}/v2/directions/driving-hgv/geojson"
    try:
        resp = _session.post(url, json={"coordinates": [[start[1], start[0]], [finish[1], finish[0]]]},
                             headers={"Authorization": cfg["ORS_API_KEY"], "User-Agent": cfg["USER_AGENT"]},
                             timeout=cfg["HTTP_TIMEOUT_SECONDS"])
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("routing request failed: %s", exc)
        raise RoutingError("The routing service is unavailable right now. Please try again shortly.") from exc
    if resp.status_code != 200 or not data.get("features"):
        msg = (data.get("error") or {}).get("message") if isinstance(data.get("error"), dict) else data.get("error")
        raise RoutingError(f"No drivable route found ({resp.status_code}: {msg}).")
    feat = data["features"][0]
    coords = np.array([[lat, lon] for lon, lat, *_ in feat["geometry"]["coordinates"]], dtype=float)
    summary = feat["properties"]["summary"]
    return Route(coords, summary["distance"] / METERS_PER_MILE, summary["duration"] / 3600, "ors")


PROVIDERS = {"osrm": _osrm, "ors": _ors}


def _cache_key(start, finish, provider: str) -> str:
    raw = f"{provider}:{start[0]:.4f},{start[1]:.4f}:{finish[0]:.4f},{finish[1]:.4f}"
    return "route:" + hashlib.sha1(raw.encode()).hexdigest()


def get_route(start: tuple[float, float], finish: tuple[float, float]) -> tuple[Route, int]:
    """Returns (route, number_of_external_calls_made) where the count is 0 on a cache hit."""
    provider = settings.ROUTE_PLANNER["ROUTING_PROVIDER"]
    if provider not in PROVIDERS:
        raise RoutingError(f"Unknown ROUTING_PROVIDER '{provider}'.")
    key = _cache_key(start, finish, provider)
    cached = cache.get(key)
    if cached is not None:
        return Route.from_cache(cached), 0
    route = PROVIDERS[provider](start, finish)
    if len(route.coords) < 2:
        raise RoutingError("Routing service returned an empty route.")
    # Keep the provider's road distance as the source of truth, but make sure the
    # geometry-based mileage used for station positions agrees with it.
    geo_len = cumulative_miles(route.coords)[-1]
    if geo_len > 0 and abs(geo_len - route.distance_miles) / route.distance_miles > 0.05:
        route.distance_miles = float(geo_len)
    cache.set(key, route.to_cache())
    return route, 1
