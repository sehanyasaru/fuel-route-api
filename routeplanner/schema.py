"""OpenAPI descriptions of the responses (documentation only; views build plain dicts)."""
from drf_spectacular.utils import OpenApiExample
from rest_framework import serializers


class LocationOut(serializers.Serializer):
    query = serializers.CharField()
    label = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    resolved_by = serializers.ChoiceField(choices=["coordinates", "gazetteer", "nominatim"])


class GeometryOut(serializers.Serializer):
    type = serializers.CharField(default="LineString")
    coordinates = serializers.ListField(child=serializers.ListField(child=serializers.FloatField()),
                                        help_text="[lon, lat] pairs, thinned to at most 800 points")


class RouteOut(serializers.Serializer):
    distance_miles = serializers.FloatField()
    duration_hours = serializers.FloatField()
    provider = serializers.CharField()
    geometry = GeometryOut(required=False, help_text="Omitted when include_geometry=false")


class StationOut(serializers.Serializer):
    opis_id = serializers.IntegerField()
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()


class FuelStopOut(serializers.Serializer):
    stop = serializers.IntegerField()
    mile_marker = serializers.FloatField(help_text="Miles from the start along the route")
    distance_from_route_miles = serializers.FloatField()
    station = StationOut()
    price_per_gallon = serializers.FloatField()
    gallons = serializers.FloatField()
    cost = serializers.FloatField()


class SummaryOut(serializers.Serializer):
    number_of_stops = serializers.IntegerField()
    total_fuel_cost = serializers.FloatField()
    total_gallons_purchased = serializers.FloatField()
    total_gallons_used = serializers.FloatField()
    average_price_paid = serializers.FloatField(allow_null=True)
    average_price_along_route = serializers.FloatField(allow_null=True)
    savings_vs_average_price = serializers.FloatField(allow_null=True)
    stations_considered = serializers.IntegerField()
    corridor_miles = serializers.FloatField()


class MetaOut(serializers.Serializer):
    cache_hit = serializers.BooleanField()
    routing_api_calls = serializers.IntegerField()
    geocoding_api_calls = serializers.IntegerField()
    external_api_calls = serializers.IntegerField()
    timings_ms = serializers.DictField(child=serializers.FloatField())


class VehicleOut(serializers.Serializer):
    range_miles = serializers.FloatField()
    mpg = serializers.FloatField()
    start_fuel_percent = serializers.FloatField()


class RoutePlanOut(serializers.Serializer):
    start = LocationOut()
    finish = LocationOut()
    route = RouteOut()
    vehicle = VehicleOut()
    fuel_stops = FuelStopOut(many=True)
    summary = SummaryOut()
    meta = MetaOut()
    map_url = serializers.URLField(help_text="Interactive map of this plan (reuses the cached result)")


class ErrorOut(serializers.Serializer):
    error = serializers.ChoiceField(choices=["invalid_location", "no_feasible_plan", "routing_failed"])
    detail = serializers.CharField()


class HealthOut(serializers.Serializer):
    status = serializers.CharField()
    stations_loaded = serializers.IntegerField()
    average_price = serializers.FloatField(allow_null=True)
    routing_provider = serializers.CharField()


# Real response from a live run (New York -> Los Angeles via OSRM), shortened to two stops.
PLAN_EXAMPLE = OpenApiExample(
    "New York, NY -> Los Angeles, CA (shortened)",
    response_only=True,
    value={
        "start": {"query": "New York, NY", "label": "New York, NY", "lat": 40.74838, "lon": -73.996705,
                  "resolved_by": "gazetteer"},
        "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 33.973093,
                   "lon": -118.247896, "resolved_by": "gazetteer"},
        "route": {"distance_miles": 2800.6, "duration_hours": 49.88, "provider": "osrm"},
        "vehicle": {"range_miles": 500.0, "mpg": 10.0, "start_fuel_percent": 0},
        "fuel_stops": [
            {"stop": 1, "mile_marker": 6.2, "distance_from_route_miles": 4.9,
             "station": {"opis_id": 62790, "name": "7-ELEVEN #40084", "address": "US-46/US-1/US-9",
                         "city": "Palisades Park", "state": "NJ", "lat": 40.846238, "lon": -73.995436},
             "price_per_gallon": 3.099, "gallons": 39.21, "cost": 121.51},
            {"stop": 4, "mile_marker": 1335.7, "distance_from_route_miles": 6.8,
             "station": {"opis_id": 68368, "name": "AKAL TRAVEL CENTER", "address": "I-80 EX 360",
                         "city": "Waco", "state": "NE", "lat": 40.919826, "lon": -97.453352},
             "price_per_gallon": 2.799, "gallons": 50.0, "cost": 139.95},
        ],
        "summary": {"number_of_stops": 7, "total_fuel_cost": 860.6, "total_gallons_purchased": 280.06,
                    "total_gallons_used": 280.06, "average_price_paid": 3.073,
                    "average_price_along_route": 3.423, "savings_vs_average_price": 98.06,
                    "stations_considered": 229, "corridor_miles": 10.0},
        "meta": {"cache_hit": True, "routing_api_calls": 0, "geocoding_api_calls": 0,
                 "external_api_calls": 0, "timings_ms": {"total": 1.7}},
        "map_url": "http://127.0.0.1:8000/api/v1/route-plan/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA"
                   "&corridor_miles=10.0&start_fuel_percent=0&stop_penalty=10",
    },
)
