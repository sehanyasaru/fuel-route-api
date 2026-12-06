from django.conf import settings
from django.db.models import Avg, Count
from django.shortcuts import render
from django.urls import reverse
from django.utils.http import urlencode
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import FuelStation
from .schema import PLAN_EXAMPLE, ErrorOut, HealthOut, RoutePlanOut
from .serializers import RoutePlanQuerySerializer
from .services.geocoding import LocationError
from .services.planner import PlanningError, PlanRequest, build_plan
from .services.routing import RoutingError


def _plan_request(data) -> PlanRequest:
    s = RoutePlanQuerySerializer(data=data)
    s.is_valid(raise_exception=True)
    v = s.validated_data
    return PlanRequest(
        start=v["start"], finish=v["finish"],
        corridor_miles=v.get("corridor_miles") or settings.ROUTE_PLANNER["CORRIDOR_MILES"],
        start_fuel_percent=v["start_fuel_percent"], stop_penalty=v["stop_penalty"],
        include_geometry=v["include_geometry"],
    )


def _run(req: PlanRequest):
    """Returns (plan, None) or (None, error Response)."""
    try:
        return build_plan(req), None
    except LocationError as exc:
        return None, Response({"error": "invalid_location", "detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except PlanningError as exc:
        return None, Response({"error": "no_feasible_plan", "detail": str(exc)},
                              status=status.HTTP_422_UNPROCESSABLE_ENTITY)
    except RoutingError as exc:
        return None, Response({"error": "routing_failed", "detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


PLAN_RESPONSES = {
    200: OpenApiResponse(RoutePlanOut, examples=[PLAN_EXAMPLE]),
    400: OpenApiResponse(ErrorOut, description="Invalid input or unknown location (with spelling suggestions)"),
    422: OpenApiResponse(ErrorOut, description="No feasible plan, e.g. a stretch longer than the range has no station"),
    502: OpenApiResponse(ErrorOut, description="The routing service failed"),
}


class RoutePlanView(APIView):
    """Plan a trip: route, cheapest fuel stops (500-mile range, 10 mpg) and total fuel cost.

    GET  /api/v1/route-plan/?start=Chicago, IL&finish=Denver, CO
    POST /api/v1/route-plan/  {"start": "Chicago, IL", "finish": "Denver, CO"}
    """

    @extend_schema(summary="Plan a trip (query parameters)", parameters=[RoutePlanQuerySerializer],
                   responses=PLAN_RESPONSES, tags=["route plan"])
    def get(self, request):
        return self._handle(request, request.query_params)

    @extend_schema(summary="Plan a trip (JSON body)", request=RoutePlanQuerySerializer,
                   responses=PLAN_RESPONSES, tags=["route plan"])
    def post(self, request):
        return self._handle(request, request.data)

    def _handle(self, request, data):
        req = _plan_request(data)
        plan, error = _run(req)
        if error:
            return error
        params = {"start": req.start, "finish": req.finish, "corridor_miles": req.corridor_miles,
                  "start_fuel_percent": req.start_fuel_percent, "stop_penalty": req.stop_penalty}
        plan = {**plan, "map_url": request.build_absolute_uri(f"{reverse('route-map')}?{urlencode(params)}")}
        return Response(plan)


class RouteMapView(APIView):
    """HTML map (Leaflet + OpenStreetMap) of the route and fuel stops.

    Uses the same cached plan as the JSON endpoint, so opening the map right after
    the API call makes no extra routing request."""

    @extend_schema(summary="Interactive HTML map of a plan", parameters=[RoutePlanQuerySerializer],
                   responses={(200, "text/html"): OpenApiTypes.STR}, tags=["route plan"])
    def get(self, request):
        req = _plan_request(request.query_params)
        plan, error = _run(req)
        if error:
            return render(request, "routeplanner/map.html", {"error": error.data["detail"]}, status=error.status_code)
        return render(request, "routeplanner/map.html", {"plan": plan})


class HealthView(APIView):
    @extend_schema(summary="Service health and loaded data", responses=HealthOut, tags=["health"])
    def get(self, request):
        agg = FuelStation.objects.aggregate(n=Count("id"), avg=Avg("retail_price"))
        return Response({"status": "ok", "stations_loaded": agg["n"],
                         "average_price": round(float(agg["avg"]), 3) if agg["avg"] else None,
                         "routing_provider": settings.ROUTE_PLANNER["ROUTING_PROVIDER"]})
