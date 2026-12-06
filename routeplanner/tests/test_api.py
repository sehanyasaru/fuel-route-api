import pytest
from django.core.management import call_command
from django.urls import reverse

from routeplanner.models import FuelStation

URL = "/api/v1/route-plan/"


@pytest.mark.django_db
def test_plan_happy_path(client, corridor_stations, fake_router):
    r = client.get(URL, {"start": "Chicago, IL", "finish": "Denver, CO"})
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["start"]["label"] == "Chicago, IL" and body["finish"]["label"] == "Denver, CO"
    assert body["route"]["geometry"]["type"] == "LineString"
    s = body["summary"]
    assert s["number_of_stops"] == len(body["fuel_stops"]) >= 2
    assert s["total_gallons_purchased"] == pytest.approx(s["total_gallons_used"], abs=0.05)
    assert s["total_fuel_cost"] == pytest.approx(sum(x["cost"] for x in body["fuel_stops"]), abs=0.05)
    # every leg between stops fits in the 500-mile range
    marks = [0.0] + [x["mile_marker"] for x in body["fuel_stops"]] + [body["route"]["distance_miles"]]
    assert max(b - a for a, b in zip(marks, marks[1:])) <= 500 + 25
    assert body["meta"]["routing_api_calls"] == 1 and body["meta"]["external_api_calls"] == 1
    assert body["map_url"].startswith("http://testserver/api/v1/route-plan/map/?")


@pytest.mark.django_db
def test_repeat_request_makes_no_external_calls(client, corridor_stations, fake_router):
    params = {"start": "Chicago, IL", "finish": "Denver, CO"}
    first = client.get(URL, params).json()
    second = client.get(URL, params).json()
    assert len(fake_router) == 1
    assert second["meta"]["cache_hit"] is True and second["meta"]["external_api_calls"] == 0
    assert second["summary"] == first["summary"]


@pytest.mark.django_db
def test_map_reuses_cached_plan(client, corridor_stations, fake_router):
    body = client.get(URL, {"start": "Chicago, IL", "finish": "Denver, CO"}).json()
    page = client.get(body["map_url"].replace("http://testserver", ""))
    assert page.status_code == 200
    html = page.content.decode()
    assert "leaflet" in html and "Chicago, IL" in html and "plan-data" in html
    assert len(fake_router) == 1


@pytest.mark.django_db
def test_post_json_body(client, corridor_stations, fake_router):
    r = client.post(URL, {"start": "41.8781,-87.6298", "finish": "Denver, CO", "include_geometry": False},
                    content_type="application/json")
    assert r.status_code == 200
    assert "geometry" not in r.json()["route"]


@pytest.mark.django_db
def test_validation_errors(client, fake_router):
    assert client.get(URL, {"start": "Chicago, IL"}).status_code == 400
    r = client.get(URL, {"start": "Chicago, IL", "finish": "Narnia, ZZ"})
    assert r.status_code == 400 and r.json()["error"] == "invalid_location"
    assert client.get(URL, {"start": "Chicago, IL", "finish": "Denver, CO", "corridor_miles": 500}).status_code == 400
    assert fake_router == []


@pytest.mark.django_db
def test_no_station_reachable_returns_422(client, fake_router):
    FuelStation.objects.create(opis_id=1, name="LONELY", address="x", city="Chicago", state="IL",
                               retail_price=3.1, latitude=41.8781, longitude=-87.6298)
    r = client.get(URL, {"start": "Chicago, IL", "finish": "Denver, CO"})
    assert r.status_code == 422 and r.json()["error"] == "no_feasible_plan"


@pytest.mark.django_db
def test_load_stations_real_file(client):
    call_command("load_stations")
    assert FuelStation.objects.count() == 6626
    assert not FuelStation.objects.exclude(state__regex=r"^[A-Z]{2}$").exists()
    assert not FuelStation.objects.filter(state__in=["ON", "AB", "BC", "QC"]).exists()
    s = FuelStation.objects.get(opis_id=105)       # 6 price rows in the file
    assert s.price_records == 6 and float(s.retail_price) == pytest.approx(3.337, abs=0.001)
    health = client.get(reverse("health")).json()
    assert health["stations_loaded"] == 6626


@pytest.mark.django_db
def test_map_page_sends_referrer_for_tile_servers(client, corridor_stations, fake_router):
    page = client.get("/api/v1/route-plan/map/", {"start": "Chicago, IL", "finish": "Denver, CO"})
    assert page["Referrer-Policy"] == "strict-origin-when-cross-origin"
    html = page.content.decode()
    assert "tile.openstreetmap.org" in html and "arcgisonline.com" in html


@pytest.mark.django_db
def test_openapi_schema_and_docs(client):
    schema = client.get("/api/schema/", HTTP_ACCEPT="application/json")
    assert schema.status_code == 200
    spec = schema.json()
    assert spec["info"]["title"] == "Fuel Route API"
    params = {p["name"] for p in spec["paths"]["/api/v1/route-plan/"]["get"]["parameters"]}
    assert {"start", "finish", "start_fuel_percent", "corridor_miles", "stop_penalty"} <= params
    assert {"200", "400", "422", "502"} <= set(spec["paths"]["/api/v1/route-plan/"]["get"]["responses"])
    for url in ("/api/docs/", "/api/redoc/"):
        assert client.get(url).status_code == 200
