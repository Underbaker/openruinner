import os
from dataclasses import dataclass
from math import pi

import httpx
from fastapi import HTTPException

from api.schemas.parcours import Coordinate, GenerateRequest
from api.services.geo import (
    decode_polyline,
    destination,
    encode_polyline,
    initial_bearing_deg,
    interpolate,
    path_distance_m,
)
from api.services.road_types import classify_road

DEFAULT_VALHALLA_BASE_URL = "https://valhalla1.openstreetmap.de"


@dataclass
class GeneratedRoute:
    coordinates: list[Coordinate]
    routing_mode: str
    warning: str | None
    road_segments: list[dict]


def _loop_locations(request: GenerateRequest) -> list[Coordinate]:
    radius = request.distance_km * 1000 / (2 * pi)
    return [request.start] + [
        destination(request.start, bearing, radius) for bearing in (0, 90, 180, 270)
    ] + [request.start]


def _locations(request: GenerateRequest) -> list[Coordinate]:
    if request.shape == "boucle":
        return _loop_locations(request)
    if request.end is None:
        raise ValueError("Le point d’arrivée est requis pour ce type de parcours.")
    if request.shape == "ligne":
        return [request.start, request.end]
    return [request.start, request.end, request.start]


def _valhalla_locations(request: GenerateRequest, locations: list[Coordinate]) -> list[dict]:
    return [
        {
            "lat": point[0],
            "lon": point[1],
            **(
                {"type": "through"}
                if request.shape == "boucle" and 0 < index < len(locations) - 1
                else {}
            ),
        }
        for index, point in enumerate(locations)
    ]


def _scaled_end(request: GenerateRequest, distance_m: float) -> Coordinate:
    if request.end is None:
        raise ValueError("Le point d’arrivée est requis pour ce type de parcours.")
    if request.start == request.end:
        raise ValueError("Le départ et l’arrivée doivent être différents.")
    bearing = initial_bearing_deg(request.start, request.end)
    return destination(request.start, bearing, distance_m)


def _demo_coordinates(request: GenerateRequest) -> list[Coordinate]:
    if request.shape == "boucle":
        radius = request.distance_km * 1000 / (2 * pi)
        return [destination(request.start, index * 360 / 64, radius) for index in range(65)]

    if request.shape == "ligne":
        end = _scaled_end(request, request.distance_km * 1000)
        return [interpolate(request.start, end, index / 50) for index in range(51)]

    end = _scaled_end(request, request.distance_km * 500)
    forward = [interpolate(request.start, end, index / 40) for index in range(41)]
    return forward + list(reversed(forward[:-1]))


def _valhalla_coordinates(payload: dict) -> list[Coordinate]:
    legs = payload.get("trip", {}).get("legs", [])
    points: list[Coordinate] = []
    for leg in legs:
        shape = leg.get("shape")
        if not shape:
            continue
        decoded = decode_polyline(shape, precision=6)
        if points and decoded:
            decoded = decoded[1:]
        points.extend(decoded)
    return points


def _road_segments(payload: dict, coordinates: list[Coordinate]) -> list[dict]:
    if not coordinates:
        return []

    segments: list[dict] = []
    previous_key: tuple | None = None
    for edge in payload.get("edges", []):
        start = edge.get("begin_shape_index")
        end = edge.get("end_shape_index")
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        start = max(0, min(start, len(coordinates) - 1))
        end = max(0, min(end, len(coordinates) - 1))
        if end <= start:
            continue

        raw_names = edge.get("names") or []
        if isinstance(raw_names, str):
            names = [raw_names]
        else:
            names = [name for name in raw_names if isinstance(name, str)]
        road_class = edge.get("road_class") if isinstance(edge.get("road_class"), str) else None
        use = edge.get("use") if isinstance(edge.get("use"), str) else None
        cycle_lane = edge.get("cycle_lane") if isinstance(edge.get("cycle_lane"), str) else None
        bicycle_network = (
            edge.get("bicycle_network") if isinstance(edge.get("bicycle_network"), int) else None
        )
        kind = classify_road(road_class, use, cycle_lane, bicycle_network, names)
        key = (kind, tuple(names), road_class, use, cycle_lane, bicycle_network)
        segment = {
            "start_index": start,
            "end_index": end,
            "kind": kind,
            "names": names,
            "road_class": road_class,
            "use": use,
            "cycle_lane": cycle_lane,
            "bicycle_network": bicycle_network,
        }
        if previous_key == key and start <= segments[-1]["end_index"] + 1:
            segments[-1]["end_index"] = end
        else:
            segments.append(segment)
        previous_key = key

    return segments


async def generate_route(request: GenerateRequest) -> GeneratedRoute:
    base_url = os.environ.get("VALHALLA_BASE_URL", "").strip() or DEFAULT_VALHALLA_BASE_URL
    if base_url == "demo":
        return GeneratedRoute(
            coordinates=_demo_coordinates(request),
            routing_mode="demo",
            warning="Mode démo explicite : le tracé ne suit pas les routes.",
            road_segments=[],
        )

    locations = _locations(request)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{base_url.rstrip('/')}/route",
                json={
                    "locations": _valhalla_locations(request, locations),
                    "costing": "bicycle",
                    "costing_options": {
                        "bicycle": {"use_roads": 0.0 if request.avoid_national_roads else 0.25}
                    },
                    "directions_options": {"units": "kilometers"},
                },
            )
            response.raise_for_status()
            payload = response.json()
            coordinates = _valhalla_coordinates(payload)
            road_segments: list[dict] = []
            if len(coordinates) >= 2:
                attributes_response = await client.post(
                    f"{base_url.rstrip('/')}/trace_attributes",
                    json={
                        "encoded_polyline": encode_polyline(coordinates),
                        "costing": "bicycle",
                        "shape_match": "map_snap",
                        "filters": {
                            "attributes": [
                                "edge.names",
                                "edge.road_class",
                                "edge.use",
                                "edge.cycle_lane",
                                "edge.bicycle_network",
                                "edge.begin_shape_index",
                                "edge.end_shape_index",
                            ],
                            "action": "include",
                        },
                    },
                )
                attributes_response.raise_for_status()
                road_segments = _road_segments(attributes_response.json(), coordinates)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Valhalla inaccessible ou réponse invalide.") from exc

    if len(coordinates) < 2:
        raise HTTPException(status_code=502, detail="Valhalla n’a renvoyé aucune trace exploitable.")

    distance_m = path_distance_m(coordinates)
    expected_m = request.distance_km * 1000
    warning = None
    if abs(distance_m - expected_m) / expected_m > 0.2:
        warning = (
            f"Distance réelle : {distance_m / 1000:.1f} km "
            f"(demandée : {request.distance_km:.1f} km)."
        )
    return GeneratedRoute(
        coordinates=coordinates,
        routing_mode="valhalla",
        warning=warning,
        road_segments=road_segments,
    )
