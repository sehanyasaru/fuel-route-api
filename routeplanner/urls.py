from django.urls import path

from .views import HealthView, RouteMapView, RoutePlanView

urlpatterns = [
    path("route-plan/", RoutePlanView.as_view(), name="route-plan"),
    path("route-plan/map/", RouteMapView.as_view(), name="route-map"),
    path("health/", HealthView.as_view(), name="health"),
]
