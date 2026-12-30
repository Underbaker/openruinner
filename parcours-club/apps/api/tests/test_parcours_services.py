import asyncio
import json
import os
import random
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from api.schemas.parcours import GenerateRequest, RoadSegment
from api.services.duplicates import find_duplicates
from api.services.geo import (
    decode_polyline,
    encode_polyline,
    interpolate,
    loop_shape_parameters,
    path_distance_m,
)
from api.services.gpx import coordinates_to_gpx, parse_gpx
from api.services.road_types import classify_road, cycleway_distance_m
from api.services.routing import (
    MAX_AVOID_LOCATIONS,
    MAX_OUTBOUND_EXCLUSIONS,
    _exclusion_locations,
    _post_with_retry,
    _repeat_exclusions,
    _route_return,
    _valhalla_locations,
    generate_route,
)
from api.services.brouter import brouter_route_repetitions, coordinate_repeats
from api.services.wind import headwind_component_kmh, route_headwind_halves, wind_label
from db.models.parcours import Parcours

os.environ["VALHALLA_MIN_INTERVAL"] = "0"
os.environ["BROUTER_MIN_INTERVAL"] = "0"

LOOP_GPX = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><name>Boucle test</name><trkseg>
    <trkpt lat="45.0000" lon="6.0000" />
    <trkpt lat="45.0000" lon="6.0100" />
    <trkpt lat="45.0100" lon="6.0100" />
    <trkpt lat="45.0100" lon="6.0000" />
    <trkpt lat="45.0000" lon="6.0000" />
  </trkseg></trk>
</gpx>
"""

OUT_AND_BACK_GPX = """<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Aller-retour</name><trkseg>
<trkpt lat="45.0" lon="6.0" /><trkpt lat="45.0" lon="6.01" /><trkpt lat="45.0" lon="6.0" />
</trkseg></trk></gpx>"""

LINE_GPX = """<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Ligne</name><trkseg>
<trkpt lat="45.0" lon="6.0" /><trkpt lat="45.0" lon="6.01" />
</trkseg></trk></gpx>"""


def _record(name: str, coordinates: list[list[float]], distance_m: float) -> Parcours:
    return Parcours(
        id=uuid4(),
        name=name,
        source="test",
        shape="inconnu",
        distance_m=distance_m,
        coordinates=coordinates,
    )


def test_parse_loop_gpx() -> None:
    parsed = parse_gpx(LOOP_GPX.encode(), "boucle.gpx")
    assert parsed.name == "Boucle test"
    assert parsed.shape == "boucle"
    assert parsed.distance_m > 3000
    assert parsed.coordinates[0] == parsed.coordinates[-1]


def test_parse_out_and_back_and_line_shapes() -> None:
    assert parse_gpx(OUT_AND_BACK_GPX.encode(), "aller.gpx").shape == "aller_retour"
    assert parse_gpx(LINE_GPX.encode(), "ligne.gpx").shape == "ligne"


def test_parse_invalid_gpx() -> None:
    with pytest.raises(ValueError, match="invalide"):
        parse_gpx(b"not xml", "bad.gpx")
    with pytest.raises(ValueError, match="trace exploitable"):
        parse_gpx(b"<gpx xmlns='http://www.topografix.com/GPX/1/1' />", "empty.gpx")


def test_gpx_export_contains_track_points() -> None:
    parsed = parse_gpx(LOOP_GPX.encode(), "boucle.gpx")
    exported = coordinates_to_gpx(parsed.name, parsed.coordinates)
    assert "Boucle test" in exported
    assert exported.count("<trkpt") == len(parsed.coordinates)


def test_decode_standard_polyline() -> None:
    points = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5)
    expected = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    assert len(points) == len(expected)
    for point, expected_point in zip(points, expected, strict=True):
        assert point == pytest.approx(expected_point)


def test_duplicate_detection_exact_close_and_distinct() -> None:
    coordinates = [[45.0, 6.0], [45.0, 6.01], [45.01, 6.01], [45.0, 6.0]]
    existing = _record("Existant", coordinates, 3000)
    candidate = _record("Candide", coordinates, 3000)
    assert find_duplicates(candidate, [existing])[0].level == "exact"

    close = _record("Proche", [[45.001, 6.001], [45.001, 6.011], [45.011, 6.011], [45.001, 6.001]], 3300)
    assert find_duplicates(close, [existing])[0].level == "proche"

    distinct = _record("Lointain", [[48.0, 2.0], [48.0, 2.01], [48.01, 2.01], [48.0, 2.0]], 3000)
    assert find_duplicates(distinct, [existing]) == []


def test_demo_generation_respects_distance_and_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VALHALLA_BASE_URL", "demo")
    loop = GenerateRequest(name="Boucle", distance_km=10, shape="boucle", start=(45.0, 6.0))
    generated = asyncio.run(generate_route(loop))
    assert generated.routing_mode == "demo"
    assert path_distance_m(generated.coordinates) == pytest.approx(10_000, rel=0.05)
    assert generated.coordinates[0] == pytest.approx(generated.coordinates[-1])

    line = GenerateRequest(
        name="Ligne", distance_km=20, shape="ligne", start=(45.0, 6.0), end=(45.0, 6.1)
    )
    generated_line = asyncio.run(generate_route(line))
    assert path_distance_m(generated_line.coordinates) == pytest.approx(20_000, rel=0.05)

    out_and_back = GenerateRequest(
        name="Aller-retour",
        distance_km=12,
        shape="aller_retour",
        start=(45.0, 6.0),
        end=(45.0, 6.1),
    )
    generated_return = asyncio.run(generate_route(out_and_back))
    assert path_distance_m(generated_return.coordinates) == pytest.approx(12_000, rel=0.05)
    assert generated_return.coordinates[0] == pytest.approx(generated_return.coordinates[-1])


@pytest.mark.parametrize(("avoid_national_roads", "expected_use_roads"), [(False, 0.25), (True, 0.0)])
def test_generation_uses_public_valhalla_by_default(
    monkeypatch: pytest.MonkeyPatch, avoid_national_roads: bool, expected_use_roads: float
) -> None:
    monkeypatch.delenv("VALHALLA_BASE_URL", raising=False)
    requests: list[httpx.Request] = []
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/route":
            return httpx.Response(
                200,
                json={"trip": {"legs": [{"shape": "_p~iF~ps|U_ulLnnqC_mqNvxq`@"}]}},
                request=request,
            )
        return httpx.Response(
            200,
            json={
                "edges": [
                    {
                        "begin_shape_index": 0,
                        "end_shape_index": 2,
                        "names": ["Cycle path"],
                        "road_class": "service_other",
                        "use": "cycleway",
                        "cycle_lane": "dedicated",
                        "bicycle_network": 1,
                    }
                ]
            },
            request=request,
        )

    def client_factory(timeout: float) -> httpx.AsyncClient:
        return real_client(timeout=timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    request = GenerateRequest(
        name="Ligne",
        distance_km=20,
        shape="ligne",
        start=(45.0, 6.0),
        end=(45.0, 6.1),
        avoid_national_roads=avoid_national_roads,
    )
    generated = asyncio.run(generate_route(request))

    assert generated.routing_mode == "valhalla"
    assert len(requests) == 2
    assert str(requests[0].url) == "https://valhalla1.openstreetmap.de/route"
    assert str(requests[1].url) == "https://valhalla1.openstreetmap.de/trace_attributes"
    assert generated.road_segments[0]["kind"] == "cycleway"
    payload = json.loads(requests[0].content)
    assert payload["costing"] == "bicycle"
    assert payload["costing_options"]["bicycle"]["use_roads"] == expected_use_roads


def test_polyline_roundtrip_and_loop_waypoints() -> None:
    points = [(48.4463, 1.4892), (48.45, 1.5), (48.44, 1.48)]
    decoded = decode_polyline(encode_polyline(points))
    assert len(decoded) == len(points)
    for point, expected in zip(decoded, points, strict=True):
        assert point == pytest.approx(expected)

    request = GenerateRequest(name="Boucle", distance_km=5, shape="boucle", start=points[0])
    payload = _valhalla_locations(request, [points[0], points[1], points[0]])
    assert [location.get("type") for location in payload] == [None, "through", None]


def test_road_types_and_cycleway_distance() -> None:
    assert classify_road("secondary", "road", "none", 0, ["N 10"]) == "national"
    assert classify_road("secondary", "road", "none", 0, ["D 939"]) == "departmental"
    assert classify_road("service_other", "cycleway", "none", 0, []) == "cycleway"

    coordinates = [(45.0, 6.0), (45.0, 6.001), (45.0, 6.002)]
    segments = [
        RoadSegment(start_index=0, end_index=1, kind="cycleway"),
        RoadSegment(start_index=1, end_index=2, kind="national"),
    ]
    assert cycleway_distance_m(coordinates, segments) == pytest.approx(
        path_distance_m(coordinates[:2])
    )


def test_exclusion_locations_respect_valhalla_avoid_limit() -> None:
    coordinates = [(45.0 + index * 0.001, 6.0) for index in range(500)]
    exclusions = _exclusion_locations(coordinates)
    assert 0 < len(exclusions) <= MAX_OUTBOUND_EXCLUSIONS
    assert _exclusion_locations([coordinates[0]]) == []


def test_repeat_exclusions_never_exceed_valhalla_avoid_limit() -> None:
    coordinates = [(45.0 + index * 0.0001, 6.0) for index in range(200)]
    way_ids = [1] * 50 + [2] * 50 + [1] * 50 + [2] * 49
    edges = [
        {"way_id": way_id, "begin_shape_index": index, "end_shape_index": index + 1}
        for index, way_id in enumerate(way_ids)
    ]
    existing = [{"lat": 40.0 + index * 0.001, "lon": 5.0} for index in range(49)]
    payload = {"edges": edges}

    updated = _repeat_exclusions(payload, coordinates, existing)
    assert len(updated) == MAX_AVOID_LOCATIONS
    assert _repeat_exclusions(payload, coordinates, updated) == updated


def test_route_return_retries_with_fewer_exclusions() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        if len(payload.get("exclude_locations", [])) > 10:
            return httpx.Response(400, json={"error": "too many avoid locations"}, request=request)
        return httpx.Response(200, json={"trip": {"legs": []}}, request=request)

    async def run() -> dict:
        request = GenerateRequest(name="Boucle", distance_km=60, shape="boucle", start=(45.0, 6.0))
        exclusions = [{"lat": 45.0 + index * 0.001, "lon": 6.0} for index in range(20)]
        locations = [{"lat": 45.0, "lon": 6.0}, {"lat": 45.1, "lon": 6.1}]
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await _route_return(client, "https://valhalla.test", request, locations, exclusions)

    result = asyncio.run(run())
    assert result["trip"]["legs"] == []
    assert len(calls) == 2
    assert len(calls[0]["exclude_locations"]) == 20
    assert len(calls[1]["exclude_locations"]) == 10


def test_headwind_component_and_label() -> None:
    assert headwind_component_kmh(20, 0, 0) == pytest.approx(20)
    assert headwind_component_kmh(20, 0, 180) == pytest.approx(-20)
    assert headwind_component_kmh(20, 0, 90) == pytest.approx(0, abs=1e-9)
    assert wind_label(0) == "Nord"
    assert wind_label(90) == "Est"
    assert wind_label(270) == "Ouest"
    assert wind_label(359) == "Nord"


def test_route_headwind_halves() -> None:
    coordinates = [(45.0, 6.0), (45.001, 6.0), (45.002, 6.0), (45.001, 6.0), (45.0, 6.0)]
    first_half, second_half = route_headwind_halves(coordinates, 20, 0)
    assert first_half == pytest.approx(20)
    assert second_half == pytest.approx(-20)


def _install_wind_mock(
    monkeypatch: pytest.MonkeyPatch,
    outbound: list[tuple[float, float]],
    returning: list[tuple[float, float]],
    wind_speed: float = 20.0,
    wind_direction: float = 0.0,
) -> list[dict]:
    monkeypatch.delenv("VALHALLA_BASE_URL", raising=False)
    monkeypatch.delenv("OPEN_METEO_BASE_URL", raising=False)
    start = outbound[0]
    route_calls: list[dict] = []
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "hourly": {
                        "time": ["2026-01-15T10:00"],
                        "wind_speed_10m": [wind_speed],
                        "wind_direction_10m": [wind_direction],
                    }
                },
                request=request,
            )
        if request.url.path == "/route":
            payload = json.loads(request.content)
            route_calls.append(payload)
            first = payload["locations"][0]
            points = outbound if (first["lat"], first["lon"]) == start else returning
            return httpx.Response(
                200,
                json={"trip": {"legs": [{"shape": encode_polyline(points)}]}},
                request=request,
            )
        edges = [
            {
                "way_id": way_id,
                "begin_shape_index": index,
                "end_shape_index": index + 1,
                "names": [f"Route {way_id}"],
                "road_class": "residential",
                "use": "road",
                "cycle_lane": "none",
                "bicycle_network": 0,
            }
            for index, way_id in enumerate([1, 2, 3, 1])
        ]
        return httpx.Response(200, json={"edges": edges}, request=request)

    def client_factory(timeout: object) -> httpx.AsyncClient:
        return real_client(timeout=timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    return route_calls


def test_loop_generation_oriented_into_wind(monkeypatch: pytest.MonkeyPatch) -> None:
    start = (45.0, 6.0)
    outbound = [start, (45.005, 6.0), (45.01, 6.0)]
    returning = [outbound[-1], (45.005, 6.005), start]
    route_calls = _install_wind_mock(monkeypatch, outbound, returning)
    request = GenerateRequest(
        name="Boucle",
        distance_km=5,
        shape="boucle",
        start=start,
        departure_at=datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
    )

    generated = asyncio.run(generate_route(request))

    first_waypoint = route_calls[0]["locations"][1]
    assert first_waypoint["lat"] > start[0]
    assert generated.wind is not None
    assert generated.wind.headwind_second_half_kmh < generated.wind.headwind_first_half_kmh


def test_line_generation_warns_about_headwind(monkeypatch: pytest.MonkeyPatch) -> None:
    start = (45.0, 6.0)
    end = (45.0, 6.01)
    _install_wind_mock(monkeypatch, [start, end], [end, start], wind_speed=30.0, wind_direction=90.0)
    request = GenerateRequest(
        name="Ligne",
        distance_km=2,
        shape="ligne",
        start=start,
        end=end,
        departure_at=datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc),
    )

    generated = asyncio.run(generate_route(request))

    assert generated.wind is not None
    assert generated.wind.speed_kmh == 30
    assert "Vent de face sur la deuxième moitié" in (generated.warning or "")


def test_loop_generation_rejects_distance_above_public_limit() -> None:
    request = GenerateRequest(name="Boucle", distance_km=201, shape="boucle", start=(45.0, 6.0))
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(generate_route(request))
    assert exc_info.value.status_code == 422
    assert "200 km" in str(exc_info.value.detail)


def test_valhalla_max_distance_error_is_clear(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VALHALLA_BASE_URL", raising=False)
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error_code": 154,
                "error": "Path distance exceeds the max distance limit: 150000 meters",
            },
            request=request,
        )

    def client_factory(timeout: object) -> httpx.AsyncClient:
        return real_client(timeout=timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    request = GenerateRequest(name="Boucle", distance_km=200, shape="boucle", start=(45.0, 6.0))
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(generate_route(request))
    assert exc_info.value.status_code == 422
    assert "150 km" in str(exc_info.value.detail)


def _install_echo_mock(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    monkeypatch.delenv("VALHALLA_BASE_URL", raising=False)
    route_calls: list[dict] = []
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/route":
            payload = json.loads(request.content)
            route_calls.append(payload)
            points = [(location["lat"], location["lon"]) for location in payload["locations"]]
            dense = (
                [interpolate(points[0], points[-1], index / 4) for index in range(5)]
                if len(points) == 2
                else points
            )
            return httpx.Response(
                200,
                json={"trip": {"legs": [{"shape": encode_polyline(dense)}]}},
                request=request,
            )
        return httpx.Response(200, json={"edges": []}, request=request)

    def client_factory(timeout: object) -> httpx.AsyncClient:
        return real_client(timeout=timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    return route_calls


def test_loop_generation_varies_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    route_calls = _install_echo_mock(monkeypatch)
    request = GenerateRequest(name="Boucle", distance_km=5, shape="boucle", start=(45.0, 6.0))

    asyncio.run(generate_route(request, rng=random.Random(0)))
    first_waypoint = route_calls[0]["locations"][1]
    route_calls.clear()
    asyncio.run(generate_route(request, rng=random.Random(1)))
    second_waypoint = route_calls[0]["locations"][1]

    assert first_waypoint != second_waypoint


def test_loop_generation_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    route_calls = _install_echo_mock(monkeypatch)
    request = GenerateRequest(name="Boucle", distance_km=5, shape="boucle", start=(45.0, 6.0))

    generated = asyncio.run(generate_route(request, rng=random.Random(0)))

    assert generated.coordinates[0] == generated.coordinates[-1]
    assert len(route_calls) > 2


def test_repeat_exclusions_target_repeated_roads() -> None:
    coordinates = [(45.0 + index * 0.001, 6.0) for index in range(20)]
    way_ids = [1] * 5 + [2] * 5 + [1] * 5 + [2] * 5
    edges = [
        {"way_id": way_id, "begin_shape_index": index, "end_shape_index": index + 1}
        for index, way_id in enumerate(way_ids)
    ]

    updated = _repeat_exclusions({"edges": edges}, coordinates, [])

    assert len(updated) == 2
    assert updated[0]["lat"] == pytest.approx(coordinates[10][0])
    assert updated[1]["lat"] == pytest.approx(coordinates[15][0])


def test_post_with_retry_retries_connect_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json={"ok": True}, request=request)

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    async def run() -> dict:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await _post_with_retry(client, "https://valhalla.test/route", {})

    assert asyncio.run(run()) == {"ok": True}
    assert calls == 2


def test_valhalla_and_brouter_failure_is_clear(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VALHALLA_BASE_URL", raising=False)
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate limited"}, request=request)

    def client_factory(timeout: object) -> httpx.AsyncClient:
        return real_client(timeout=timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    request = GenerateRequest(name="Boucle", distance_km=60, shape="boucle", start=(45.0, 6.0))
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(generate_route(request, rng=random.Random(0)))
    assert exc_info.value.status_code == 502
    assert "Valhalla et BRouter" in str(exc_info.value.detail)


def test_generation_falls_back_to_brouter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VALHALLA_BASE_URL", "http://valhalla.test")
    real_client = httpx.AsyncClient

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != "brouter.de":
            raise httpx.ConnectError("valhalla down", request=request)
        points = [
            tuple(float(value) for value in part.split(","))
            for part in request.url.params["lonlats"].split("|")
        ]
        coordinates = [[lon, lat, 0.0] for lon, lat in points]
        return httpx.Response(
            200,
            json={
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {},
                        "geometry": {"type": "LineString", "coordinates": coordinates},
                    }
                ],
            },
            request=request,
        )

    def client_factory(timeout: object) -> httpx.AsyncClient:
        return real_client(timeout=timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    request = GenerateRequest(name="Boucle", distance_km=5, shape="boucle", start=(45.0, 6.0))

    generated = asyncio.run(generate_route(request, rng=random.Random(0)))

    assert generated.routing_mode == "brouter"
    assert generated.coordinates[0] == generated.coordinates[-1]


def test_coordinate_repeats_detects_out_and_back() -> None:
    forward = [(45.0 + index * 0.0001, 6.0) for index in range(50)]
    backward = [(45.0 + index * 0.0001, 6.0) for index in range(49, -1, -1)]
    assert coordinate_repeats(forward + backward) > 0


def test_coordinate_repeats_accepts_simple_loop() -> None:
    coordinates = [(45.0, 6.0), (45.001, 6.0), (45.001, 6.001), (45.0, 6.001), (45.0, 6.0)]
    assert coordinate_repeats(coordinates) <= 1


def test_loop_shape_parameters() -> None:
    rng = random.Random(0)
    assert loop_shape_parameters("circle", rng)[:3] == (12, 0.02, 0.02)
    assert loop_shape_parameters("square", rng)[:3] == (4, 0.02, 0.02)
    count, radial_jitter, angle_jitter, center_jitter, size_jitter = loop_shape_parameters(
        "random", rng
    )
    assert 3 <= count <= 8
    assert radial_jitter == 0.3
    assert angle_jitter == 0.15
    assert center_jitter == 45
    assert size_jitter == 0.15

    request = GenerateRequest(name="Boucle", distance_km=5, shape="boucle", start=(45.0, 6.0))
    assert request.loop_style == "random"


def test_brouter_route_repetitions_detects_repeated_segments() -> None:
    coordinates = [(45.0, 6.0), (45.001, 6.0), (45.002, 6.0)]
    header = ["Longitude", "Latitude", "Distance", "WayTags"]
    rows = [
        [600000000, 450000000, 10, "highway=secondary"],
        [600010000, 450000000, 10, "highway=secondary"],
        [600000000, 450000000, 10, "reversedirection=yes highway=secondary"],
        [600010000, 450000000, 10, "highway=primary"],
    ]
    payload = {"features": [{"properties": {"messages": [header, *rows]}}]}
    assert brouter_route_repetitions(payload, coordinates) >= 1


def test_brouter_route_repetitions_accepts_unique_segments() -> None:
    coordinates = [(45.0, 6.0), (45.001, 6.0), (45.002, 6.0), (45.003, 6.0)]
    header = ["Longitude", "Latitude", "Distance", "WayTags"]
    rows = [
        [600000000, 450000000, 10, "highway=secondary"],
        [600010000, 450000000, 10, "highway=secondary"],
        [600020000, 450000000, 10, "highway=primary"],
    ]
    payload = {"features": [{"properties": {"messages": [header, *rows]}}]}
    assert brouter_route_repetitions(payload, coordinates) == 0
