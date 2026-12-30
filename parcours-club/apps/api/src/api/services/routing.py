import os
from dataclasses import dataclass
from math import pi

import httpx
from fastapi import HTTPException

from api.schemas.parcours import Coordinate, GenerateRequest
from api.services.geo import (
    decode_polyline,
    destination,
    initial_bearing_deg,
    interpolate,
    path_distance_m,
)

DEFAULT_VALHALLA_BASE_URL = "https://valhalla1.openstreetmap.de"


@dataclass
class GeneratedRoute:
    coordinates: list[Coordinate]
    routing_mode: str
    warning: str | None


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


async def generate_route(request: GenerateRequest) -> GeneratedRoute:
    base_url = os.environ.get("VALHALLA_BASE_URL", "").strip() or DEFAULT_VALHALLA_BASE_URL
    if base_url == "demo":
        return GeneratedRoute(
            coordinates=_demo_coordinates(request),
            routing_mode="demo",
            warning="Mode démo explicite : le tracé ne suit pas les routes.",
        )

    locations = _locations(request)
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{base_url.rstrip('/')}/route",
                json={
                    "locations": [{"lat": point[0], "lon": point[1]} for point in locations],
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
    return GeneratedRoute(coordinates=coordinates, routing_mode="valhalla", warning=warning)
