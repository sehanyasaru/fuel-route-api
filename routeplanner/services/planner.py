"""Glue: start/finish text -> route -> stations along it -> cheapest fuel plan.

External calls per request:
  * routing: exactly 1 on a new trip, 0 when the route is cached
  * geocoding: 0 for "City, ST" or "lat,lng" inputs (offline); 1 per free-text address
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass

import numpy as np
from django.conf import settings
from django.core.cache import cache

from ..models import FuelStation
from . import geocoding, routing
from .geo import simplify
from .optimizer import InfeasibleRouteError, plan_fuel_stops
from .stations import get_index, stations_along_route


class PlanningError(ValueError):
    """Valid request, but no plan is possible (e.g. no station near the start)."""


@dataclass(frozen=True)
class PlanRequest:
    start: str
    finish: str
    corridor_miles: float
    start_fuel_percent: float
    stop_penalty: float
    include_geometry: bool = True

    def cache_key(self) -> str:
        raw = json.dumps([self.start.strip().lower(), self.finish.strip().lower(), self.corridor_miles,
                          self.start_fuel_percent, self.stop_penalty], sort_keys=True)
        return "plan:" + hashlib.sha1(raw.encode()).hexdigest()


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


def build_plan(req: PlanRequest) -> dict:
    """Return the full JSON-ready plan. Whole results are cached by request parameters."""
    t_total = time.perf_counter()
    cached = cache.get(req.cache_key())
    if cached is not None:
        cached = dict(cached)
        cached["meta"] = {**cached["meta"], "cache_hit": True, "external_api_calls": 0,
                          "routing_api_calls": 0, "geocoding_api_calls": 0,
                          "timings_ms": {"total": _ms(t_total)}}
        return _strip_geometry(cached, req)

    cfg = settings.ROUTE_PLANNER
    range_miles, mpg = cfg["VEHICLE_RANGE_MILES"], cfg["VEHICLE_MPG"]
    timings = {}

    t = time.perf_counter()
    start = geocoding.resolve(req.start)
    finish = geocoding.resolve(req.finish)
    geocode_calls = sum(loc.source == "nominatim" for loc in (start, finish))
    timings["geocoding"] = _ms(t)

    t = time.perf_counter()
    route, routing_calls = routing.get_route((start.lat, start.lon), (finish.lat, finish.lon))
    timings["routing"] = _ms(t)

    t = time.perf_counter()
    index = get_index()
    cand = stations_along_route(route.coords, route.distance_miles, req.corridor_miles, index)
    timings["station_search"] = _ms(t)

    t = time.perf_counter()
    cand = _cheapest_per_location(cand, index.price)
    start_fuel_miles = range_miles * req.start_fuel_percent / 100.0
    positions = cand.mile_marker.copy()
    if start_fuel_miles <= 0 and route.distance_miles > 0:
        # Empty tank: the first fill-up happens at a station near the start. Stations within
        # ORIGIN_RADIUS_MILES are treated as "before departure" (mile 0), so the fuel for that
        # first short hop is included in the first purchase and the total covers the whole trip.
        near = positions <= cfg["ORIGIN_RADIUS_MILES"]
        if not near.any():
            raise PlanningError(
                f"No fuel station within {cfg['ORIGIN_RADIUS_MILES']:.0f} miles of the start to fill an empty "
                f"tank. Pass start_fuel_percent > 0 or widen corridor_miles.")
        positions[near] = 0.0
    try:
        plan = plan_fuel_stops(positions, index.price[cand.index_rows], route.distance_miles,
                               range_miles=range_miles, mpg=mpg, start_fuel_miles=start_fuel_miles,
                               stop_penalty=req.stop_penalty)
    except InfeasibleRouteError as exc:
        raise PlanningError(f"{exc} Try a wider corridor_miles.") from exc
    timings["optimization"] = _ms(t)

    # Station details only for the chosen stops (one small query).
    chosen_rows = [cand.index_rows[p.station] for p in plan.purchases]
    db_ids = [int(index.ids[r]) for r in chosen_rows]
    details = FuelStation.objects.in_bulk(db_ids)
    stops = []
    for n, p in enumerate(plan.purchases, 1):
        s = details[int(index.ids[cand.index_rows[p.station]])]
        stops.append({
            "stop": n,
            "mile_marker": round(float(cand.mile_marker[p.station]), 1),
            "distance_from_route_miles": round(float(cand.offset_miles[p.station]), 1),
            "station": {"opis_id": s.opis_id, "name": s.name, "address": s.address,
                        "city": s.city, "state": s.state, "lat": s.latitude, "lon": s.longitude},
            "price_per_gallon": round(float(s.retail_price), 3),
            "gallons": round(p.gallons, 2),
            "cost": round(p.cost, 2),
        })

    gallons_needed = route.distance_miles / mpg
    avg_price = float(np.mean(index.price[cand.index_rows])) if len(cand.index_rows) else None
    result = {
        "start": start.as_dict(),
        "finish": finish.as_dict(),
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_hours, 2),
            "provider": route.provider,
            "geometry": {"type": "LineString",
                         "coordinates": [[round(lon, 5), round(lat, 5)] for lat, lon in simplify(route.coords)]},
        },
        "vehicle": {"range_miles": range_miles, "mpg": mpg,
                    "start_fuel_percent": req.start_fuel_percent},
        "fuel_stops": stops,
        "summary": {
            "number_of_stops": len(stops),
            "total_fuel_cost": round(plan.total_cost, 2),
            "total_gallons_purchased": round(plan.total_gallons, 2),
            "total_gallons_used": round(gallons_needed, 2),
            "average_price_paid": round(plan.total_cost / plan.total_gallons, 3) if plan.total_gallons else None,
            "average_price_along_route": round(avg_price, 3) if avg_price else None,
            "savings_vs_average_price": (round(avg_price * plan.total_gallons - plan.total_cost, 2)
                                         if avg_price and plan.total_gallons else None),
            "stations_considered": int(len(cand.index_rows)),
            "corridor_miles": req.corridor_miles,
        },
        "meta": {
            "cache_hit": False,
            "routing_api_calls": routing_calls,
            "geocoding_api_calls": geocode_calls,
            "external_api_calls": routing_calls + geocode_calls,
            "timings_ms": {**timings, "total": _ms(t_total)},
        },
    }
    cache.set(req.cache_key(), result)
    return _strip_geometry(result, req)


def _cheapest_per_location(cand, prices):
    """Stations in the same town share coordinates; only the cheapest one there can matter."""
    if len(cand.index_rows) == 0:
        return cand
    order = np.lexsort((prices[cand.index_rows], np.round(cand.mile_marker, 2)))
    pos = np.round(cand.mile_marker[order], 2)
    first = np.concatenate([[True], pos[1:] != pos[:-1]])
    keep = np.sort(order[first])
    return type(cand)(cand.index_rows[keep], cand.mile_marker[keep], cand.offset_miles[keep])


def _strip_geometry(result: dict, req: PlanRequest) -> dict:
    if req.include_geometry:
        return result
    out = dict(result)
    out["route"] = {k: v for k, v in result["route"].items() if k != "geometry"}
    return out
