from rest_framework import serializers


class RoutePlanQuerySerializer(serializers.Serializer):
    """Inputs for a route plan (query string for GET, JSON body for POST)."""

    start = serializers.CharField(max_length=200, help_text="'City, ST' or 'lat,lng' (USA), e.g. 'Chicago, IL'")
    finish = serializers.CharField(max_length=200, help_text="'City, ST' or 'lat,lng' (USA), e.g. 'Denver, CO'")
    corridor_miles = serializers.FloatField(
        required=False, min_value=1, max_value=50,
        help_text="How far from the route a station may be (default 10).")
    start_fuel_percent = serializers.FloatField(
        required=False, min_value=0, max_value=100, default=0,
        help_text="Tank level at departure. 0 (default) = empty: all trip fuel is bought along the route.")
    stop_penalty = serializers.FloatField(
        required=False, min_value=0, max_value=500, default=10,
        help_text="$ value of the time one extra stop costs (default 10). The planner avoids stops that "
                  "save less than this; 0 = pure minimum fuel cost.")
    include_geometry = serializers.BooleanField(required=False, default=True)
