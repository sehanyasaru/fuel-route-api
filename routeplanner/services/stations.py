"""In-memory spatial index of fuel stations, and "which stations are along this route?".

All ~6,600 US stations are loaded from the database once per process into numpy
arrays (a few hundred KB). Finding the stations along a route is then a KD-tree
query against the densified route, which takes milliseconds.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from .geo import chord_to_miles, cumulative_miles, densify, miles_to_chord, to_unit_vectors

_lock = threading.Lock()
_index: "StationIndex | None" = None


@dataclass
class StationIndex:
    ids: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    price: np.ndarray
    xyz: np.ndarray

    @classmethod
    def from_db(cls) -> "StationIndex":
        from ..models import FuelStation

        rows = list(FuelStation.objects.values_list("id", "latitude", "longitude", "retail_price"))
        arr = np.array(rows, dtype=float) if rows else np.zeros((0, 4))
        return cls(arr[:, 0].astype(int), arr[:, 1], arr[:, 2], arr[:, 3], to_unit_vectors(arr[:, 1], arr[:, 2]))

    def __len__(self) -> int:
        return len(self.ids)


def get_index() -> StationIndex:
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                _index = StationIndex.from_db()
    return _index


def reset_index() -> None:
    """Call after (re)loading stations so the next request rebuilds the index."""
    global _index
    with _lock:
        _index = None


@dataclass
class RouteCandidates:
    index_rows: np.ndarray       # rows in the StationIndex
    mile_marker: np.ndarray      # distance along the route to the closest point
    offset_miles: np.ndarray     # straight-line distance from the route


def stations_along_route(route_coords: np.ndarray, route_miles: float, corridor_miles: float,
                         index: StationIndex | None = None) -> RouteCandidates:
    index = index or get_index()
    empty = RouteCandidates(np.zeros(0, int), np.zeros(0), np.zeros(0))
    if len(index) == 0:
        return empty

    # 1) cheap bounding-box prefilter (corridor margin in degrees, generous for longitude)
    margin = corridor_miles / 69.0 + 0.05
    lat_min, lon_min = route_coords.min(axis=0) - [margin, margin * 2]
    lat_max, lon_max = route_coords.max(axis=0) + [margin, margin * 2]
    rows = np.where((index.lat >= lat_min) & (index.lat <= lat_max)
                    & (index.lon >= lon_min) & (index.lon <= lon_max))[0]
    if len(rows) == 0:
        return empty

    # 2) nearest point on the densified route for each remaining station
    dense = densify(route_coords, max_step_miles=0.5)
    cum = cumulative_miles(dense)
    scale = route_miles / cum[-1] if cum[-1] > 0 else 1.0  # align with the provider's road distance
    tree = cKDTree(to_unit_vectors(dense[:, 0], dense[:, 1]))
    dist, nearest = tree.query(index.xyz[rows], k=1, distance_upper_bound=miles_to_chord(corridor_miles))
    ok = np.isfinite(dist)
    return RouteCandidates(rows[ok], cum[nearest[ok]] * scale, chord_to_miles(dist[ok]))
