"""Small, dependency-free geometry helpers (miles, WGS84 lat/lon)."""
from __future__ import annotations

import numpy as np

EARTH_RADIUS_MILES = 3958.7613


def haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def to_unit_vectors(lat, lon) -> np.ndarray:
    """Lat/lon -> 3D unit vectors, so Euclidean (chord) distance is monotone in great-circle distance."""
    lat, lon = np.radians(lat), np.radians(lon)
    return np.column_stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])


def miles_to_chord(miles: float) -> float:
    return 2 * np.sin(miles / (2 * EARTH_RADIUS_MILES))


def chord_to_miles(chord):
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2, 0, 1))


def cumulative_miles(coords: np.ndarray) -> np.ndarray:
    """coords: (N, 2) lat/lon. Returns distance from the first point to each point."""
    seg = haversine_miles(coords[:-1, 0], coords[:-1, 1], coords[1:, 0], coords[1:, 1])
    return np.concatenate([[0.0], np.cumsum(seg)])


def densify(coords: np.ndarray, max_step_miles: float = 0.5) -> np.ndarray:
    """Insert points so no two consecutive points are more than `max_step_miles` apart.

    Long straight interstate segments can have vertices many miles apart; densifying
    makes "nearest route point" an accurate stand-in for "nearest point on the route"."""
    seg = haversine_miles(coords[:-1, 0], coords[:-1, 1], coords[1:, 0], coords[1:, 1])
    pieces = np.maximum(1, np.ceil(seg / max_step_miles).astype(int))
    out = [coords[:1]]
    for i, n in enumerate(pieces):
        t = (np.arange(1, n + 1) / n)[:, None]
        out.append(coords[i] + t * (coords[i + 1] - coords[i]))
    return np.vstack(out)


def decode_polyline(encoded: str, precision: int = 6) -> np.ndarray:
    """Decode a Google encoded polyline (OSRM uses precision 6 with `polyline6`)."""
    coords, index, lat, lng = [], 0, 0, 0
    factor = 10 ** precision
    while index < len(encoded):
        for is_lng in (False, True):
            result, shift = 0, 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if is_lng:
                lng += delta
            else:
                lat += delta
        coords.append((lat / factor, lng / factor))
    return np.array(coords, dtype=float)


def encode_polyline(coords: np.ndarray, precision: int = 6) -> str:
    """Inverse of decode_polyline (used by tests and fake routing providers)."""
    factor = 10 ** precision
    out, prev = [], (0, 0)
    for lat, lng in coords:
        cur = (int(round(lat * factor)), int(round(lng * factor)))
        for v in (cur[0] - prev[0], cur[1] - prev[1]):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        prev = cur
    return "".join(out)


def simplify(coords: np.ndarray, max_points: int = 800) -> np.ndarray:
    """Evenly thin a polyline for display, always keeping both ends."""
    if len(coords) <= max_points:
        return coords
    idx = np.unique(np.linspace(0, len(coords) - 1, max_points).round().astype(int))
    return coords[idx]
