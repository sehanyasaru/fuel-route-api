"""Turn the user's start/finish text into coordinates.

Accepted inputs, in order of preference:
  1. "lat,lng"                    e.g. "41.8781,-87.6298"   (no API call)
  2. "City, ST" / "City, State"   e.g. "Chicago, IL"         (offline gazetteer, no API call)
  3. anything else                e.g. "1600 Amphitheatre Pkwy, Mountain View"
                                  -> Nominatim, one call, only if GEOCODER_FALLBACK="nominatim"

The same gazetteer is used by `load_stations` to place the fuel stations, so
station and city coordinates are consistent.
"""
from __future__ import annotations

import csv
import difflib
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import requests
from django.conf import settings

logger = logging.getLogger(__name__)
DATA_DIR = Path(settings.BASE_DIR) / "data"

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
STATE_BY_NAME = {name.upper(): code for code, name in US_STATES.items()}

# A handful of station cities missing from the gazetteer (spelling variants / CDPs).
MANUAL_CITY_COORDS = {
    "PORT WENTWORTH|GA": (32.1491, -81.1632),
    "ELIZABETHPORT|NJ": (40.6481, -74.1810),
    "BROOKPARK|OH": (41.3984, -81.8046),
    "EVERGREEN|AL": (31.4335, -86.9567),
    "HENRICO|VA": (37.5506, -77.4605),
    "UNIVERSITY PARK|IL": (41.4434, -87.6842),
}

# Rough bounding boxes: contiguous US, Alaska, Hawaii.
US_BOXES = [(24.3, 49.5, -125.0, -66.8), (51.0, 71.6, -180.0, -129.9), (18.8, 22.4, -160.5, -154.7)]


class LocationError(ValueError):
    """The input could not be turned into a US location."""


@dataclass(frozen=True)
class Location:
    query: str
    label: str
    lat: float
    lon: float
    source: str  # "coordinates" | "gazetteer" | "nominatim"

    def as_dict(self) -> dict:
        return {"query": self.query, "label": self.label, "lat": round(self.lat, 6),
                "lon": round(self.lon, 6), "resolved_by": self.source}


def normalize_city(name: str) -> str:
    s = re.sub(r"[.']", "", str(name).strip().upper())
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"^(ST|STE) ", "SAINT ", s)
    s = re.sub(r"^MT ", "MOUNT ", s)
    s = re.sub(r"^FT ", "FORT ", s)
    return s


def in_usa(lat: float, lon: float) -> bool:
    return any(a <= lat <= b and c <= lon <= d for a, b, c, d in US_BOXES)


@lru_cache(maxsize=1)
def gazetteer() -> dict[str, tuple[float, float, str]]:
    """{"CHICAGO|IL": (lat, lon, "Chicago, IL")} from data/us_cities.csv (MIT licensed)."""
    table: dict[str, tuple[float, float, str]] = {}
    with open(DATA_DIR / "us_cities.csv", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            key = f"{normalize_city(row['CITY'])}|{row['STATE_CODE']}"
            table.setdefault(key, (float(row["LATITUDE"]), float(row["LONGITUDE"]),
                                   f"{row['CITY']}, {row['STATE_CODE']}"))
    for key, (lat, lon) in MANUAL_CITY_COORDS.items():
        city, st = key.split("|")
        table.setdefault(key, (lat, lon, f"{city.title()}, {st}"))
    return table


def lookup_city(city: str, state: str) -> tuple[float, float, str] | None:
    return gazetteer().get(f"{normalize_city(city)}|{state.upper()}")


_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def _parse_city_state(text: str) -> tuple[str, str] | None:
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) >= 2:
        city, state = parts[-2], parts[-1]
    else:  # "Dallas TX"
        m = re.match(r"^(.*\S)\s+([A-Za-z]{2})$", text.strip())
        if not m:
            return None
        city, state = m.groups()
    state = state.strip().upper()
    state = STATE_BY_NAME.get(state, state)
    state = re.sub(r"\s+\d{5}(-\d{4})?$", "", state)  # "IL 60601"
    if state not in US_STATES:
        return None
    return city, state


def _suggestions(city: str, state: str) -> list[str]:
    prefix = f"|{state}"
    names = [k.split("|")[0] for k in gazetteer() if k.endswith(prefix)]
    close = difflib.get_close_matches(normalize_city(city), names, n=3, cutoff=0.75)
    return [f"{c.title()}, {state}" for c in close]


def _nominatim(text: str) -> Location:
    cfg = settings.ROUTE_PLANNER
    try:
        resp = requests.get(
            cfg["NOMINATIM_URL"],
            params={"q": text, "format": "json", "limit": 1, "countrycodes": "us"},
            headers={"User-Agent": cfg["USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        resp.raise_for_status()
        hits = resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("geocoding request failed: %s", exc)
        raise LocationError(f"Could not look up '{text}' right now. Use 'City, ST' or 'lat,lng'.") from exc
    if not hits:
        raise LocationError(f"No US location found for '{text}'.")
    lat, lon = float(hits[0]["lat"]), float(hits[0]["lon"])
    return Location(text, hits[0].get("display_name", text), lat, lon, "nominatim")


def resolve(text: str) -> Location:
    """Resolve one start/finish string. Raises LocationError with a helpful message."""
    text = (text or "").strip()
    if not text:
        raise LocationError("Location is required.")

    m = _COORD_RE.match(text)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if not in_usa(lat, lon):
            raise LocationError(f"'{text}' is not inside the USA (expected 'lat,lng').")
        return Location(text, f"{lat:.5f}, {lon:.5f}", lat, lon, "coordinates")

    parsed = _parse_city_state(text)
    if parsed:
        hit = lookup_city(*parsed)
        if hit:
            lat, lon, label = hit
            return Location(text, label, lat, lon, "gazetteer")

    hint = ""
    if parsed:
        sugg = _suggestions(*parsed)
        hint = f" Did you mean: {', '.join(sugg)}?" if sugg else ""

    if settings.ROUTE_PLANNER["GEOCODER_FALLBACK"] == "nominatim":
        try:
            loc = _nominatim(text)
        except LocationError as exc:
            raise LocationError(f"{exc}{hint}") from exc
        if not in_usa(loc.lat, loc.lon):
            raise LocationError(f"'{text}' resolved outside the USA.")
        return loc

    raise LocationError(f"Unknown US location '{text}'. Use 'City, ST' or 'lat,lng'.{hint}")
