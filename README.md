# Fuel Route API

A Django REST API that takes a start and finish location in the USA and returns:

- the driving route, as GeoJSON plus a link to an interactive map,
- the **cheapest places to refuel** along it, for a vehicle with a **500-mile range** at **10 mpg**,
- the **total fuel cost** of the trip.

<img width="1917" height="911" alt="Route map: New York to Los Angeles with optimal fuel stops" src="https://github.com/user-attachments/assets/6ef4ef41-6c4a-4443-a082-87330d053802" />


Fuel prices come from the provided file (`data/fuel_prices.csv`). Routing uses the free
[OSRM](https://project-osrm.org/) public server, which needs no API key. [OpenRouteService](https://openrouteservice.org/)
is supported as an alternative.

## Highlights

| Requirement | How it is met |
|---|---|
| Few calls to the map/routing API | **1 routing call** for a new trip. **0 calls** when the same trip is requested again or when its map is opened, because results are cached. Start and finish are located **offline**. |
| Fast responses | About 15–40 ms of server work plus the single routing call. Station search uses a KD-tree, and the stop optimiser is vectorised numpy. A repeated request takes about 1 ms. |
| Cost-optimal fuel stops | Exact dynamic programme over (station, fuel level). It is tested against brute force on 80 random cases. Optional per-stop cost (`stop_penalty`) avoids pointless tiny stops. |
| Map of the route | Every response includes `route.geometry` (GeoJSON) and a `map_url`, which opens a Leaflet/OpenStreetMap page with the route and stops. |
| Latest stable Django | Django 6.1.4 with Django REST Framework 3.18.3, on Python 3.12+. |
| Documented API | Interactive OpenAPI docs at **`/api/docs/`** (Swagger UI) and `/api/redoc/`, with parameters, response schemas, error codes and a real example. The schema validates with zero warnings. |

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
python -m pip install -r requirements-dev.txt
python manage.py migrate
python manage.py load_stations       # loads and locates 6,626 US stations (~2 s, no internet needed)
python manage.py runserver
```

Then open
<http://127.0.0.1:8000/api/v1/route-plan/?start=New%20York,%20NY&finish=Los%20Angeles,%20CA>,
try it in the browser at <http://127.0.0.1:8000/api/docs/>, or import `postman_collection.json` into Postman.

Run the tests (they need no network access):

```bash
python -m pytest -q
```

## API

### `GET /api/v1/route-plan/` (or `POST` with a JSON body)

| Parameter | Required | Default | Meaning |
|---|---|---|---|
| `start` | yes | | `"City, ST"` (e.g. `Chicago, IL`), `"City, State"`, or `"lat,lng"` |
| `finish` | yes | | same formats |
| `start_fuel_percent` | no | `0` | Tank level at departure. With `0`, every gallon for the trip is bought along the route. |
| `corridor_miles` | no | `10` | Maximum distance of a station from the route (1–50) |
| `stop_penalty` | no | `10` | Dollar value of the time an extra stop costs. Stops that save less than this are skipped. Use `0` for the absolute lowest fuel cost. |
| `include_geometry` | no | `true` | Set to `false` to leave the route line out of the response |

Response (shortened):

```jsonc
{
  "start":  {"query": "New York, NY", "label": "New York, NY", "lat": 40.71, "lon": -74.0, "resolved_by": "gazetteer"},
  "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 34.05, "lon": -118.24, "resolved_by": "gazetteer"},
  "route":  {"distance_miles": ..., "duration_hours": ..., "provider": "osrm",
             "geometry": {"type": "LineString", "coordinates": [[lon, lat], ...]}},
  "vehicle": {"range_miles": 500, "mpg": 10, "start_fuel_percent": 0},
  "fuel_stops": [
    {"stop": 1, "mile_marker": ..., "distance_from_route_miles": ...,
     "station": {"opis_id": ..., "name": "...", "address": "...", "city": "...", "state": "..", "lat": ..., "lon": ...},
     "price_per_gallon": ..., "gallons": ..., "cost": ...}
  ],
  "summary": {"number_of_stops": ..., "total_fuel_cost": ..., "total_gallons_purchased": ...,
              "total_gallons_used": ..., "average_price_paid": ..., "average_price_along_route": ...,
              "savings_vs_average_price": ..., "stations_considered": ..., "corridor_miles": 10},
  "meta": {"cache_hit": false, "routing_api_calls": 1, "geocoding_api_calls": 0, "external_api_calls": 1,
           "timings_ms": {"geocoding": ..., "routing": ..., "station_search": ..., "optimization": ..., "total": ...}},
  "map_url": "http://127.0.0.1:8000/api/v1/route-plan/map/?start=..."
}
```

Errors return a clear JSON body and the right status code:
- `400`: invalid input or unknown location (with spelling suggestions)
- `422`: no feasible plan, e.g. a stretch longer than 500 miles with no station
- `502`: the routing service failed

### `GET /api/v1/route-plan/map/?start=...&finish=...`
An HTML map (Leaflet, with OpenStreetMap tiles and an Esri fallback; no API keys) of the route, fuel stops, costs and a summary panel. It reuses the cached plan, so it makes no extra routing calls.

### `GET /api/docs/` · `GET /api/redoc/` · `GET /api/schema/`
Interactive Swagger UI, ReDoc, and the raw OpenAPI 3 schema (generated by drf-spectacular).

### `GET /api/v1/health/`
Returns the number of loaded stations, the average price and the active routing provider.

## How it works

```
start, finish ──► geocoding (offline) ──► routing (1 API call, cached) ──► stations near route ──► optimiser ──► JSON + map
```

1. **Data loading (`load_stations`)**: the price file has no coordinates. The command keeps the US rows
   (620 Canadian rows are skipped) and merges the 7,531 US price rows into 6,626 stations by OPIS ID, averaging
   duplicate prices. It places each station at its city's coordinates using an offline US city gazetteer
   (`data/us_cities.csv`, MIT licensed). This locates **100%** of US stations without calling any geocoding API.
2. **Geocoding inputs** (`services/geocoding.py`): `"City, ST"` and `"lat,lng"` inputs are resolved offline. Free-text
   addresses fall back to Nominatim (one call each). Set `GEOCODER_FALLBACK=off` to stay fully offline.
3. **Routing** (`services/routing.py`): one OSRM request with `overview=full&geometries=polyline6` returns the whole road
   geometry and distance. The result is cached by coordinates.
4. **Stations along the route** (`services/stations.py`): all stations are held in memory as numpy arrays. The route is
   densified to 0.5-mile spacing and put in a KD-tree on 3D unit vectors. Each station's nearest route point gives its
   **mile marker** and its **distance from the route**. The cheapest station per location is kept.
5. **Optimisation** (`services/optimizer.py`): a dynamic programme over (station, fuel in tank), at 0.1-mile
   resolution. Each station's "buy" step is a prefix-minimum, so the whole plan takes O(stations × fuel levels)
   vectorised operations (a few ms for hundreds of stations). The result is the **exact minimum cost**, and the tests
   check it against brute-force search.

## Assumptions

- **Tank and consumption:** 500-mile range means a 50-gallon tank at 10 mpg.
- **Starting fuel:** by default the trip starts with an empty tank, and stations within 25 miles of the start count as
  "fill up before leaving". So `total_fuel_cost` covers fuel for the whole trip (`total_gallons_purchased` =
  distance ÷ 10). Pass `start_fuel_percent` to start with fuel in the tank.
- **Arrival:** the vehicle arrives with an empty tank, because buying extra fuel near the end would only add cost.
- **Station locations:** stations are placed at their city's centre, so `distance_from_route_miles` is approximate and
  the corridor defaults to 10 miles. Detour distance is not added to the cost.
- **Prices:** prices are the averaged retail prices from the file.

## Configuration (environment variables)

| Variable | Default | |
|---|---|---|
| `ROUTING_PROVIDER` | `osrm` | `ors` uses OpenRouteService (heavy-goods-vehicle profile) |
| `ORS_API_KEY` | | required for `ors` (free key) |
| `OSRM_BASE_URL` | `https://router.project-osrm.org` | point at a self-hosted OSRM in production |
| `GEOCODER_FALLBACK` | `nominatim` | `off` = offline geocoding only |
| `CORRIDOR_MILES` / `ORIGIN_RADIUS_MILES` | `10` / `25` | search defaults |
| `ROUTE_CACHE_SECONDS` | `86400` | cache lifetime |
| `CACHE_BACKEND` | LocMem | e.g. `django.core.cache.backends.redis.RedisCache` with `CACHE_LOCATION=redis://...` for multiple workers |

## Project layout

```
config/                      Django settings and URLs
routeplanner/
  models.py                  FuelStation
  management/commands/       load_stations (CSV -> DB, offline geocoding)
  services/geocoding.py      start/finish -> coordinates
  services/routing.py        OSRM / OpenRouteService client + cache
  services/stations.py       in-memory station index, stations along a route
  services/optimizer.py      exact cheapest-refuelling dynamic programme
  services/planner.py        ties it together, builds the response
  views.py, serializers.py   REST endpoints (DRF) and the map page
  schema.py                  OpenAPI response schemas and example (API docs)
  templates/routeplanner/    Leaflet map
  tests/                     111 tests: optimiser vs brute force, providers, API, docs, data loading
data/                        fuel_prices.csv (provided), us_cities.csv (gazetteer)
postman_collection.json      ready-made requests for Postman
```

## Limitations and next steps

- The public OSRM demo server is fine for evaluation but rate-limited. For production, self-host OSRM or use
  OpenRouteService with a key (`ROUTING_PROVIDER=ors`).
- Exact station coordinates (for example from OPIS or a one-off geocoding batch) would tighten the corridor and allow
  adding detour cost.
- With several worker processes, a shared cache (Redis) lets them reuse each other's routes.
